"""Native sandbox proof: an approved command through the real approval route.

Runs only in the proof job (``RAIKER_SANDBOX_PROOF`` names the leg), against the
runner ``scripts/build_native_runner.py`` installed into the package. It ties the
native proof to the application path: the owner approves a harmless ``shell``
action, and the receipt must name the boundary the leg requires. On the Windows
leg the restricted account is chosen and must refuse with its named reason,
leaving no successful receipt.

The result is written into the proof report as ``approval_route`` so the gate
(`scripts/check_sandbox_proof.py`) fails when this test is skipped.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from raiker.api.app import create_app
from raiker.cli.principal_resolver import bootstrap_owner
from raiker.storage.sqlite import SQLiteStore
from tests.test_api_approvals import _headers, _pending_approval, _token

LEG = os.environ.get("RAIKER_SANDBOX_PROOF", "")
REPORT = os.environ.get("RAIKER_SANDBOX_PROOF_REPORT", "")

#: The receipt boundary each leg must show for an approved command.
EXPECTED = {"bubblewrap": "bubblewrap", "macos_account": "macos_account", "appcontainer": "restricted_account"}
REFUSAL = "native_sandbox_account_profile_isolation_unavailable"

pytestmark = pytest.mark.skipif(not LEG, reason="the native sandbox proof job only")


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    ws = tmp_path / "ws"
    ws.mkdir()
    bootstrap_owner("owner", "Owner", workspace_root=ws)
    return ws


@pytest.fixture
def client(workspace: Path) -> TestClient:
    return TestClient(create_app(workspace))


def _receipts(workspace: Path) -> list[dict[str, object]]:
    with SQLiteStore(workspace).connect() as connection:
        rows = connection.execute("SELECT receipt_json FROM command_receipts").fetchall()
    return [json.loads(row[0]) for row in rows]


def _record(selected: str, passed: bool, detail: str) -> None:
    report = Path(REPORT)
    report.mkdir(parents=True, exist_ok=True)
    (report / "approval_route.json").write_text(
        json.dumps(
            {
                "case": "approval_route",
                "leg": LEG,
                "expected": EXPECTED.get(LEG, ""),
                "selected": selected,
                "result": "pass" if passed else "fail",
                "detail": detail,
            }
        ),
        encoding="utf-8",
    )


def test_an_approved_command_runs_on_the_legs_boundary(workspace: Path, client: TestClient) -> None:
    assert REPORT, "RAIKER_SANDBOX_PROOF_REPORT must be set with RAIKER_SANDBOX_PROOF"
    expected = EXPECTED[LEG]
    if sys.platform == "win32":
        from raiker.execution.commands.sandbox_backend import save_windows_backend

        # The hosted runner has no WSL distribution; say so explicitly, so the
        # leg measures the account path and not whatever this machine has.
        save_windows_backend(workspace, "account")
    _pending_approval(
        workspace,
        tool_name="shell",
        arguments={"command": "echo raiker-sandbox-proof", "max_output_bytes": 64},
    )
    response = client.post(
        "/api/approvals/appr_1/resolve",
        json={"approve": True, "reason": "sandbox proof"},
        headers=_headers(_token(client)),
    )
    body = response.json()
    receipts = _receipts(workspace)
    succeeded = [r for r in receipts if r.get("state") == "succeeded"]
    if expected == "restricted_account":
        text = json.dumps(body) + json.dumps(receipts)
        passed = REFUSAL in text and not succeeded and body.get("status") != "executed"
        _record(expected if REFUSAL in text else "", passed, "" if passed else text[:800])
        assert passed, text[:2000]
        return
    evidence = succeeded[0].get("evidence") if succeeded else None
    boundary = str(evidence.get("boundary", "")) if isinstance(evidence, dict) else ""
    execution = body.get("execution") or {}
    passed = (
        response.status_code == 200
        and body.get("status") == "executed"
        and execution.get("returncode") == 0
        and str(execution.get("stdout", "")).strip() == "raiker-sandbox-proof"
        and boundary == expected
    )
    _record(boundary, passed, "" if passed else json.dumps(body)[:800])
    assert passed, json.dumps({"body": body, "receipts": receipts})[:2000]
