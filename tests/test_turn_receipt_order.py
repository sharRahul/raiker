# SPDX-License-Identifier: Apache-2.0
"""Which reads a receipt names: opened in the order written, and refused ones too."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


def test_a_read_within_one_second_names_its_file(tmp_path: Path) -> None:
    from raiker.control.dashboard_parts import models

    second = "2026-12-29T10:00:00Z"
    action = {"action_id": "a", "tool_name": "read_file", "arguments": {"path": "x.txt"}}
    payloads = {
        "z": {"event_type": "action_proposed", "timestamp": second, "payload": {"action": action}},
        "b": {
            "event_type": "tool_completed", "timestamp": second,
            "payload": {"action_id": "a", "status": "success", "output": {"path": "x.txt", "status": "success"}},
        },
    }
    # The index returns newest first; the ids sort against the order of events.
    rows = [
        {"event_id": "b", "timestamp": second, "jsonl_offset": 900},
        {"event_id": "z", "timestamp": second, "jsonl_offset": 100},
    ]
    owner = next(
        item for item in vars(models).values()
        if isinstance(item, type) and hasattr(item, "turn_receipt") and item.__module__ == models.__name__
    )
    store = SimpleNamespace(
        load_session=lambda _id: {}, load_turn=lambda _id: {"session_id": "s"}, list_event_index=lambda **_: rows,
    )
    with patch("raiker.events.query.EventViewer", lambda _s: SimpleNamespace(read_event_payload=payloads.get)):
        receipt = owner.turn_receipt(SimpleNamespace(store=store), "s", "t", user_id=None, owner_principal_id="p")
    assert receipt["files"] == ["x.txt"]


def test_a_refused_read_is_named_as_not_permitted() -> None:
    from raiker.control.turn_receipt import build_turn_receipt

    action = {"action_id": "a", "tool_name": "read_file", "arguments": {"path": "repo/linked.txt"}}
    receipt = build_turn_receipt(
        "t",
        [
            {"event_type": "action_proposed", "timestamp": "", "payload": {"action": action}},
            {"event_type": "model_tool_call_refused", "timestamp": "", "payload": {"tool_name": "read_file"}},
        ],
        local_providers=frozenset(),
    )
    assert receipt["reads"] == {}
    assert receipt["failed_reads"] == [
        {"path": "repo/linked.txt", "reason": "denied", "times": 1, "suggestions": []}
    ]
