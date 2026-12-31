# SPDX-License-Identifier: Apache-2.0
"""Seed the disposable simplified UI host with approvals, without sending anything."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from raiker.storage.sqlite import SQLiteStore
from tests.test_grant_limits import _approval_for_owner


def main(workspace: Path, kind: str, key: str) -> None:
    if (workspace / ".approval-fixture").read_text() != os.environ["RAIKER_FIXTURE_TOKEN"]:
        raise SystemExit("Use the temporary host started by live_browser_smoke.py")
    if kind == "send":
        print(_approval_for_owner(
            workspace, "connector_write", {"channel": "#launch", "text": "hi"}, name=key, status="executed",
        ))
        return
    if kind != "write":
        raise SystemExit("Unknown approval kind")
    approval = _approval_for_owner(workspace, "write_file", {"path": "notes.txt", "text": "hi"}, name=key)
    store = SQLiteStore(workspace)
    store.complete_turn(f"turn_{key}", "needs_approval", "Waiting for approval")
    # The conversation restores its decision card from the suspended turn.
    store.insert_suspended_turn({
        "approval_id": approval, "session_id": f"sess_{key}", "turn_id": f"turn_{key}",
        "request_id": f"req_{key}", "principal_id": store.list_accounts()[0]["principal_id"],
        "action_id": f"act_{key}", "tool_name": "write_file", "call_id": f"call_{key}",
        "prompt_text": "do the thing", "messages_json": "[]", "options_json": "{}", "client_json": "{}",
    })
    print(approval)


if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2], sys.argv[3])
