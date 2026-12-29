"""Always allow one command; `> file`; more read-only commands."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from raiker.runtime.authority import grants, subject_grants
from raiker.runtime.authority.models import Principal, PrincipalType
from raiker.runtime.command_policy import is_read_only_command, split_output_redirect
from tests.test_grant_limits import _approval_for_owner, owner  # noqa: F401  (fixture)

HUMAN = Principal(
    principal_id="principal_owner", principal_type=PrincipalType.HUMAN, display_name="Owner"
)


@pytest.mark.parametrize(
    ("command", "words"),
    [
        ("npm test", ["npm", "test"]),
        ("npm test -- --watch", ["npm", "test"]),
        ("pytest -q tests", ["pytest"]),
        ("cargo build --release", ["cargo", "build"]),
    ],
)
def test_a_command_is_offered_by_its_first_words(command: str, words: list[str]) -> None:
    assert subject_grants.command_prefix(command) == words


@pytest.mark.parametrize(
    "command",
    [
        "npm test && rm -rf x",
        "cd sub",
        "bash -c x",
        "rm -rf build",
        "git push",
        "python app.py",
        "./run.sh",
        "ls > x",
    ],
)
def test_nothing_broad_is_offered(command: str) -> None:
    assert subject_grants.command_prefix(command) is None


def test_a_command_grant_covers_exactly_what_it_names() -> None:
    pattern = "cmd:npm test"
    assert subject_grants.subject_covers(pattern, "shell", {"command": "npm test -- --watch"})
    assert not subject_grants.subject_covers(pattern, "shell", {"command": "npm install"})
    assert not subject_grants.subject_covers(pattern, "shell", {"command": "npm test && rm x"})
    assert not subject_grants.subject_covers(pattern, "shell", {"command": "npm testing"})
    assert not subject_grants.subject_covers(pattern, "web_fetch", {"url": "https://npm.test/"})


def test_there_is_no_site_always_allow() -> None:
    # Web reads never ask, so there is nothing for a site rule to stop asking.
    assert subject_grants.pattern_for("web_fetch", {"url": "https://docs.python.org/3/"}) is None
    assert not subject_grants.valid_pattern("site:docs.python.org")
    assert not subject_grants.subject_covers(
        "site:docs.python.org", "web_fetch", {"url": "https://docs.python.org/3/"}
    )
    # A stored one is still read as a named-subject pattern, so it is never
    # mistaken for a broad effect-class pattern.
    assert subject_grants.is_subject_pattern("site:docs.python.org")


def test_a_named_grant_may_last_until_revoked_and_a_broad_one_may_not() -> None:
    record = grants.build_grant_record(
        principal_id="p",
        granted_by=HUMAN,
        action_type="shell",
        tool_name="shell",
        scope_pattern="cmd:npm test",
        risk_ceiling="high",
        until_revoked=True,
    )
    assert record["expires_at"] == grants.UNTIL_REVOKED
    with pytest.raises(grants.GrantValidationError, match="needs_low_ceiling"):
        grants.build_grant_record(
            principal_id="p",
            granted_by=HUMAN,
            action_type="shell",
            scope_pattern="*",
            risk_ceiling="high",
            until_revoked=True,
        )
    with pytest.raises(grants.GrantValidationError, match="subject_pattern_invalid"):
        grants.build_grant_record(
            principal_id="p",
            granted_by=HUMAN,
            action_type="shell",
            scope_pattern="cmd:bash",
            risk_ceiling="high",
            until_revoked=True,
        )


def test_always_allow_is_shaped_from_the_approval(owner: Any) -> None:  # noqa: F811
    client, h, ws = owner
    approval_id = _approval_for_owner(ws, "shell", {"command": "npm test -- --watch"})
    offer = client.get(f"/api/approvals/{approval_id}/always-allow", headers=h).json()
    assert (offer["kind"], offer["subject"]) == ("command", "npm test")
    made = client.post(f"/api/approvals/{approval_id}/always-allow", headers=h)
    assert made.status_code == 200, made.text
    grant = made.json()["grant"]
    assert grant["scope_pattern"] == "cmd:npm test"
    assert grant["expires_at"] == grants.UNTIL_REVOKED
    site = _approval_for_owner(ws, "web_fetch", {"url": "https://docs.python.org/3/"}, name="site")
    assert client.get(f"/api/approvals/{site}/always-allow", headers=h).json()["kind"] is None
    broad = _approval_for_owner(ws, "shell", {"command": "rm -rf build"}, name="broad")
    assert client.get(f"/api/approvals/{broad}/always-allow", headers=h).json()["kind"] is None
    refused = client.post(f"/api/approvals/{broad}/always-allow", headers=h)
    assert refused.status_code == 409


def test_a_trailing_redirect_is_recognised_only_in_its_plain_form() -> None:
    plain = split_output_redirect("ls -la > out.txt")
    assert plain is not None and (plain.command, plain.path, plain.append) == (
        "ls -la",
        "out.txt",
        False,
    )
    appended = split_output_redirect("npm test | tail -n 5 >> logs/test.log")
    assert appended is not None and appended.append and appended.command == "npm test | tail -n 5"
    for refused in [
        "ls 2> err.txt",
        "ls &> x",
        "ls > a > b",
        "cat < in",
        "ls > /etc/x",
        "ls > x && pwd",
        "> x",
    ]:
        assert split_output_redirect(refused) is None, refused
    assert not is_read_only_command("ls > out.txt")


def test_the_executor_saves_output_inside_the_workspace_only(tmp_path: Path) -> None:
    from raiker.runtime.executors.tier2_shell import ShellExecutor

    executor = ShellExecutor.__new__(ShellExecutor)
    executor._workspace_root = tmp_path.resolve()
    (tmp_path / ".git").mkdir()
    assert executor._save_output("out.txt", "a\n", append=False, cwd=".") is None
    assert executor._save_output("out.txt", "b\n", append=True, cwd=".") is None
    assert (tmp_path / "out.txt").read_text() == "a\nb\n"
    assert executor._save_output(".git/config", "x", append=False, cwd=".") is not None
    assert executor._save_output("../escape.txt", "x", append=False, cwd=".") is not None
    assert executor._save_output("missing/dir.txt", "x", append=False, cwd=".") is not None


@pytest.mark.parametrize(
    "command",
    [
        "find . -name '*.py'",
        "tree",
        "du -sh .",
        "jq .name package.json",
        "git branch",
        "git branch -a",
        "git remote -v",
    ],
)
def test_more_read_only_commands(command: str) -> None:
    assert is_read_only_command(command), command


@pytest.mark.parametrize(
    "command",
    [
        "find . -delete",
        "find . -exec rm {} ;",
        "git branch new-thing",
        "git remote add x y",
        "git branch -D main",
    ],
)
def test_their_writing_forms_still_ask(command: str) -> None:
    assert not is_read_only_command(command), command


def test_the_broker_finds_a_named_rule_for_exactly_its_command(tmp_path: Path) -> None:
    from tests.factories import tool_action
    from tests.test_model_tool_call_loop import FakeRouter, _orchestrator

    orchestrator = _orchestrator(tmp_path, FakeRouter([]))
    broker = orchestrator.tool_broker
    store = broker.store
    assert store is not None
    store.create_session("sess_x", str(tmp_path), user_id="owner")
    person = Principal(
        principal_id=broker.principal_id, principal_type=PrincipalType.HUMAN, display_name="Owner"
    )
    record = grants.build_grant_record(
        principal_id=broker.principal_id,
        granted_by=person,
        action_type="shell",
        tool_name="shell",
        scope_pattern="cmd:npm test",
        risk_ceiling="high",
        until_revoked=True,
    )
    store.insert_standing_grant(record)

    def action(command: str) -> Any:
        return tool_action("shell", {"command": command}, risk_level="high", requires_approval=True)

    assert broker._covering_limit_rule(action("npm test -- --watch"), "sess_x") is not None
    assert broker._covering_limit_rule(action("npm install"), "sess_x") is None
    assert broker._covering_limit_rule(action("npm test && rm -rf x"), "sess_x") is None
    store.revoke_standing_grant(record["grant_id"], revoked_by=broker.principal_id)
    assert broker._covering_limit_rule(action("npm test"), "sess_x") is None


def test_every_read_only_program_may_also_run() -> None:
    from raiker.runtime.command_policy import DEFAULT_ALLOWED_BINARIES, READ_ONLY_BINARIES

    assert READ_ONLY_BINARIES - {"cd"} <= DEFAULT_ALLOWED_BINARIES


def test_the_broker_runs_a_read_only_command_without_parking_it() -> None:
    from raiker.tools.broker import ToolBroker
    from tests.factories import tool_action

    def action(command: str) -> Any:
        return tool_action("shell", {"command": command}, risk_level="high", requires_approval=True)

    assert ToolBroker._is_read_only_shell(action("find . -maxdepth 1 -type d"))
    assert ToolBroker._is_read_only_shell(action("git status"))
    assert not ToolBroker._is_read_only_shell(action("npm test"))
    assert not ToolBroker._is_read_only_shell(action("ls > out.txt"))


def test_a_command_run_without_asking_says_what_authorised_it(tmp_path: Path) -> None:
    from tests.factories import tool_action
    from tests.test_model_tool_call_loop import FakeRouter, _orchestrator

    broker = _orchestrator(tmp_path, FakeRouter([])).tool_broker
    find = tool_action(
        "shell", {"command": "find . -type d"}, risk_level="high", requires_approval=True
    )
    assert broker._command_authority(find, "standing_allow") == (
        "read_only_command",
        find.action_id,
    )
    npm = tool_action("shell", {"command": "npm test"}, risk_level="high", requires_approval=True)
    assert broker._command_authority(npm, "standing_allow") == ("", "")
    broker._limit_rule_applied[npm.action_id] = {"grant_id": "grn_1"}
    assert broker._command_authority(npm, "limit_rule") == ("standing_grant", "grn_1")


def test_approving_an_mcp_call_runs_it_and_hands_the_turn_its_output(
    owner: Any,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """As in Claude: Allow once on an MCP tool call runs that call, once."""
    client, h, ws = owner
    seen: list[tuple[str, dict[str, Any], bool]] = []

    def fake_call(root: object, name: str, arguments: dict[str, Any], **kw: Any) -> dict[str, Any]:
        seen.append((name, arguments, bool(kw.get("owner_approved"))))
        return {"status": "success", "content": "TOOL-SAID-HELLO", "truncated": False}

    monkeypatch.setattr("raiker.api.routes_approvals.mcp_call", fake_call)
    approval_id = _approval_for_owner(ws, "mcp__docs__search", {"query": "llamas"}, name="mcp")
    offer = client.get(f"/api/approvals/{approval_id}/always-allow", headers=h).json()
    assert (offer["kind"], offer["subject"]) == ("mcp_tool", "mcp__docs__search")
    decided = client.post(
        f"/api/approvals/{approval_id}/resolve", json={"approve": True, "reason": ""}, headers=h
    )
    assert decided.status_code == 200, decided.text
    body = decided.json()
    assert body["status"] == "executed" and body["executes_action"] is True
    assert seen == [("mcp__docs__search", {"query": "llamas"}, True)]
    # What the tool returned never enters the event log.
    logs = [path.read_text(encoding="utf-8") for path in ws.rglob("*.jsonl")]
    assert logs and all("TOOL-SAID-HELLO" not in text for text in logs)


def test_approving_a_github_read_hands_the_waiting_turn_what_it_says(
    owner: Any,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """FIXED-1707 — read once, for the turn only, and never turned into a write."""
    from raiker.runtime.connectors import GITHUB_TOKEN_ENV
    from raiker.storage.sqlite import SQLiteStore
    from tests.test_github_connector import _enable_gate, _ok_fetch

    client, h, ws = owner
    monkeypatch.setenv(GITHUB_TOKEN_ENV, "ghp_secrettoken")
    monkeypatch.setenv("RAIKER_CONNECTOR_EGRESS_ALLOWLIST", "api.github.com")
    monkeypatch.setattr("raiker.runtime.connectors._default_fetch", _ok_fetch)
    outcomes: list[dict[str, Any]] = []

    def record(_request: Any, _store: Any, _approval: Any, outcome: dict[str, Any]) -> dict[str, Any]:
        outcomes.append(outcome)
        return {}

    monkeypatch.setattr("raiker.api.routes_approvals._record_resume_outcome", record)
    store = SQLiteStore(ws)
    row = store._row("SELECT principal_id FROM principals WHERE principal_type = 'human' LIMIT 1")
    assert row is not None
    monkeypatch.setattr("tests.test_github_connector.OWNER", str(row["principal_id"]))
    _enable_gate(ws, store)
    arguments = {"resource": "issue", "repo": "octo/repo", "number": "5", "operation": "create_comment"}
    approval_id = _approval_for_owner(ws, "github_read", arguments, name="read")
    card = client.get(f"/api/approvals/{approval_id}", headers=h).json()
    assert "reads the item above from GitHub" in str(card)
    decided = client.post(
        f"/api/approvals/{approval_id}/resolve", json={"approve": True, "reason": ""}, headers=h
    )
    assert decided.status_code == 200, decided.text
    assert decided.json()["status"] == "executed"
    assert "login button does nothing" in str(outcomes[-1])
    logs = [path.read_text(encoding="utf-8") for path in ws.rglob("*.jsonl")]
    assert logs and all("login button does nothing" not in text for text in logs)
    again = client.post(
        f"/api/approvals/{approval_id}/resolve", json={"approve": True, "reason": ""}, headers=h
    )
    assert again.status_code >= 400


def test_an_mcp_tool_always_allow_names_exactly_that_tool() -> None:
    pattern = subject_grants.pattern_for("mcp__docs__search", {"query": "x"})
    assert pattern == "mcp:mcp__docs__search"
    assert subject_grants.valid_pattern(pattern)
    assert subject_grants.subject_covers(pattern, "mcp__docs__search", {"query": "y"})
    assert not subject_grants.subject_covers(pattern, "mcp__docs__delete", {})
    assert not subject_grants.subject_covers(pattern, "mcp__other__search", {})
    assert not subject_grants.valid_pattern("mcp:not-an-mcp-tool")
