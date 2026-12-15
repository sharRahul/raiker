"""The native sandbox proof gate fails on anything short of a full pass."""

from __future__ import annotations

import json
from pathlib import Path

from scripts.check_sandbox_proof import REQUIRED, main, problems


def _write_all(report: Path, leg: str) -> None:
    report.mkdir(parents=True, exist_ok=True)
    for case, boundary in REQUIRED[leg].items():
        (report / f"{case}.json").write_text(
            json.dumps({"case": case, "leg": leg, "expected": boundary, "selected": boundary, "result": "pass", "runner": "installed"}),
            encoding="utf-8",
        )


def test_a_full_pass_on_the_expected_boundary_is_accepted(tmp_path: Path) -> None:
    _write_all(tmp_path, "bubblewrap")
    assert problems("bubblewrap", tmp_path) == []
    assert main(["--leg", "bubblewrap", "--report", str(tmp_path)]) == 0


def test_a_missing_report_fails(tmp_path: Path) -> None:
    assert problems("bubblewrap", tmp_path / "absent")


def test_a_skipped_case_fails(tmp_path: Path) -> None:
    _write_all(tmp_path, "appcontainer")
    (tmp_path / "account_refused.json").unlink()
    assert any("account_refused: missing" in line for line in problems("appcontainer", tmp_path))


def test_a_case_on_another_boundary_fails(tmp_path: Path) -> None:
    _write_all(tmp_path, "macos_account")
    entry = {"case": "outside_write", "leg": "macos_account", "selected": "seatbelt", "result": "pass", "runner": "installed"}
    (tmp_path / "outside_write.json").write_text(json.dumps(entry), encoding="utf-8")
    assert any("ran on 'seatbelt'" in line for line in problems("macos_account", tmp_path))


def test_a_failed_case_fails(tmp_path: Path) -> None:
    _write_all(tmp_path, "bubblewrap")
    entry = {"case": "process_cleanup", "leg": "bubblewrap", "selected": "bubblewrap", "result": "fail", "detail": "kept running", "runner": "installed"}
    (tmp_path / "process_cleanup.json").write_text(json.dumps(entry), encoding="utf-8")
    assert main(["--leg", "bubblewrap", "--report", str(tmp_path)]) == 1


def test_an_unknown_leg_fails(tmp_path: Path) -> None:
    assert problems("plain", tmp_path)


def test_a_report_for_another_case_fails(tmp_path: Path) -> None:
    _write_all(tmp_path, "bubblewrap")
    source = tmp_path / "workspace_write.json"
    (tmp_path / "outside_write.json").write_bytes(source.read_bytes())
    assert problems("bubblewrap", tmp_path) == ["outside_write: invalid case report"]


def test_a_case_run_against_the_debug_build_fails(tmp_path: Path) -> None:
    _write_all(tmp_path, "bubblewrap")
    entry = {"case": "temp_isolation", "leg": "bubblewrap", "selected": "bubblewrap", "result": "pass", "runner": "cargo"}
    (tmp_path / "temp_isolation.json").write_text(json.dumps(entry), encoding="utf-8")
    assert any("not the installed one" in line for line in problems("bubblewrap", tmp_path))
