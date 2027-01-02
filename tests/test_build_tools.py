"""rename_symbol, run_tests and run_command's timeout.

rename_symbol writes nothing and hands apply_patch one patch; run_tests runs
through run_command's grant and reads the output into counts and failures; a
timeout can shorten the grant's deadline but never lengthen it.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from raiker.cli.principal_resolver import bootstrap_owner
from raiker.contracts.ids import new_id
from raiker.events.writer import EventLogWriter
from raiker.models.contracts import ToolCallProposal
from raiker.models.tool_call_validation import validate_tool_call
from raiker.policy.config import StaticPolicyConfig
from raiker.policy.engine import PolicyEngine
from raiker.storage.sqlite import SQLiteStore
from raiker.tools.filesystem import apply_patch_content
from raiker.tools.refactor import rename_symbol
from raiker.tools.tests_runner import default_test_command, parse_test_output
from tests.machine_identity_helpers import IdentityBoundTestBroker as ToolBroker

# ── rename_symbol ───────────────────────────────────────────────────────────


def _project(tmp_path: Path) -> None:
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "config.py").write_text(
        "def parse_config(text):\n    return text\n\n\nparse_config_cache = {}\n", encoding="utf-8"
    )
    (tmp_path / "pkg" / "main.py").write_text(
        "from pkg.config import parse_config\n\nprint(parse_config('x'))\n", encoding="utf-8"
    )
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "dep.py").write_text("parse_config = 1\n", encoding="utf-8")


def test_rename_returns_a_patch_and_writes_nothing(tmp_path: Path) -> None:
    _project(tmp_path)
    before = (tmp_path / "pkg" / "main.py").read_text(encoding="utf-8")
    result = rename_symbol(tmp_path, "parse_config", "load_config")
    assert result["status"] == "success"
    assert result["files"] == 2 and result["occurrences"] == 3
    # Whole words only: parse_config_cache is a different name.
    assert all("load_config_cache" not in line["text"] for line in result["changed_lines"])
    assert (tmp_path / "pkg" / "main.py").read_text(encoding="utf-8") == before
    assert "node_modules" not in result["patch"]


def test_rename_patch_applies_with_apply_patch(tmp_path: Path) -> None:
    _project(tmp_path)
    result = rename_symbol(tmp_path, "parse_config", "load_config", "pkg")
    applied = apply_patch_content(tmp_path, None, result["patch"])
    assert applied["status"] == "success", applied
    assert "load_config" in (tmp_path / "pkg" / "main.py").read_text(encoding="utf-8")
    config = (tmp_path / "pkg" / "config.py").read_text(encoding="utf-8")
    assert "def load_config(" in config and "parse_config_cache" in config


def test_rename_refusals_and_clash_warning(tmp_path: Path) -> None:
    _project(tmp_path)
    assert rename_symbol(tmp_path, "parse config", "x")["error"]["type"] == "not_an_identifier"
    assert rename_symbol(tmp_path, "a", "a")["error"]["type"] == "same_name"
    assert rename_symbol(tmp_path, "nothing_here", "x")["error"]["type"] == "no_occurrences"
    clash = rename_symbol(tmp_path, "text", "parse_config", "pkg", include="config.py")
    assert clash["warning"]["new_name_already_used_in"] == ["pkg/config.py"]


# ── run_tests output reading ────────────────────────────────────────────────


def test_pytest_output() -> None:
    output = (
        "..F.\n"
        "FAILED tests/test_a.py::test_one - AssertionError: assert 1 == 2\n"
        "ERROR tests/test_b.py::test_two\n"
        "======== 1 failed, 3 passed, 1 skipped, 1 error in 0.42s ========\n"
    )
    parsed = parse_test_output(output)
    assert parsed["runner"] == "pytest"
    assert (parsed["passed"], parsed["failed"], parsed["skipped"]) == (3, 2, 1)
    assert parsed["failures"][0] == {
        "test": "tests/test_a.py::test_one",
        "message": "AssertionError: assert 1 == 2",
    }
    assert parsed["failures"][1]["test"] == "tests/test_b.py::test_two"


def test_js_output() -> None:
    output = (
        " FAIL  src/lib/math.test.ts > adds\n"
        "  ● math › adds two numbers\n"
        "Tests:       1 failed, 12 passed, 13 total\n"
    )
    parsed = parse_test_output(output)
    assert parsed["runner"] == "js"
    assert (parsed["passed"], parsed["failed"]) == (12, 1)
    assert [f["test"] for f in parsed["failures"]] == [
        "src/lib/math.test.ts",
        "math › adds two numbers",
    ]


def test_default_test_command(tmp_path: Path) -> None:
    assert default_test_command(tmp_path) is None
    (tmp_path / "package.json").write_text('{"scripts": {"test": "vitest run"}}', encoding="utf-8")
    assert default_test_command(tmp_path) == "npm test --silent"
    (tmp_path / "pyproject.toml").write_text("[project]\nname='x'\n", encoding="utf-8")
    assert default_test_command(tmp_path) == "python -m pytest -q"


# ── through the broker: grant, timeout and run_tests ────────────────────────


@pytest.fixture
def granted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[Any, str, list[dict[str, Any]]]:
    bootstrap_owner("owner", "Owner", workspace_root=tmp_path)
    store = SQLiteStore(tmp_path)
    broker = ToolBroker(
        workspace_root=tmp_path,
        policy_engine=PolicyEngine(StaticPolicyConfig(tmp_path)),
        store=store,
        writer=EventLogWriter(store),
        principal_id="principal_owner",
    )
    session_id = new_id("sess_")
    store.put_session_command_grant(
        session_id=session_id,
        principal_id="principal_owner",
        commands=[["git", "--version"], ["python", "-m", "pytest"]],
        timeout_seconds=60,
        expires_at=(datetime.now(UTC) + timedelta(minutes=5)).isoformat(),
    )
    calls: list[dict[str, Any]] = []

    def fake_run_foreground(**kwargs: Any) -> dict[str, Any]:
        calls.append(kwargs)
        return {
            "run_id": "cmd_fake",
            "returncode": 1,
            "stdout": "FAILED tests/test_x.py::test_y - boom\n==== 1 failed, 4 passed in 0.1s ====\n",
            "stderr": "",
        }

    # The real run needs the native sandbox; what matters here is what reaches it.
    monkeypatch.setattr(broker.command_service, "run_foreground", fake_run_foreground)
    return broker, session_id, calls


def _call(broker: Any, session_id: str, name: str, arguments: dict[str, Any]) -> Any:
    action = validate_tool_call(ToolCallProposal(call_id="c1", tool_name=name, arguments=arguments))
    result, decision = broker.execute(action, session_id=session_id, turn_id=new_id("turn_"))
    assert decision.decision == "allow", decision.reasons
    return result


def test_timeout_only_shortens_the_grant(granted: tuple[Any, str, list[dict[str, Any]]]) -> None:
    broker, session_id, calls = granted
    _call(broker, session_id, "run_command", {"command": "git --version", "timeout": 5})
    _call(broker, session_id, "run_command", {"command": "git --version", "timeout": 999})
    _call(broker, session_id, "run_command", {"command": "git --version"})
    assert [c["timeout_seconds"] for c in calls] == [5.0, 60.0, 60.0]


def test_a_command_stopped_by_its_limit_says_how_to_run_it_longer(
    granted: tuple[Any, str, list[dict[str, Any]]], monkeypatch: pytest.MonkeyPatch
) -> None:
    broker, session_id, _calls = granted
    monkeypatch.setattr(
        broker.command_service, "run_foreground", lambda **_: {"state": "timed_out", "returncode": -9}
    )
    hint = _call(broker, session_id, "run_command", {"command": "git --version"}).output["next"]
    assert "60-second limit" in hint and "background" in hint


def test_run_tests_reads_results(
    granted: tuple[Any, str, list[dict[str, Any]]], tmp_path: Path
) -> None:
    broker, session_id, calls = granted
    (tmp_path / "pyproject.toml").write_text("[project]\nname='x'\n", encoding="utf-8")
    result = _call(broker, session_id, "run_tests", {"timeout": 30})
    assert result.status == "success"
    output = result.output
    assert output["command"] == "python -m pytest -q"
    assert (output["passed"], output["failed"], output["all_passed"]) == (4, 1, False)
    assert output["failures"] == [{"test": "tests/test_x.py::test_y", "message": "boom"}]
    assert (
        calls[0]["argv"] == ["python", "-m", "pytest", "-q"] and calls[0]["timeout_seconds"] == 30.0
    )


def test_run_tests_respects_the_grant(granted: tuple[Any, str, list[dict[str, Any]]]) -> None:
    broker, session_id, calls = granted
    result = _call(broker, session_id, "run_tests", {"command": "npm test"})
    assert result.status == "denied" and result.error["type"] == "command_not_authorised"
    assert calls == []
