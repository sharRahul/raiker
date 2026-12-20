"""A turn whose every action was refused ends in a sentence, not reason codes."""

from __future__ import annotations

from raiker.runtime.plain_denial import plain_denial


def test_a_switched_off_permission_says_where_to_turn_it_on() -> None:
    text = plain_denial(["shell", "shell"], ["runtime_protection_preserved", "disabled_by_capability_gate"])
    assert text == "I couldn't do that: running commands is turned off in Permissions. Turn it on there, then ask again."


def test_never_is_named() -> None:
    assert "set to Never" in plain_denial(["write_file"], ["denied_by_decision_mode"])


def test_an_unknown_reason_is_not_printed_raw() -> None:
    text = plain_denial(["read_file"], ["path_outside_workspace"])
    assert "path_outside_workspace" not in text
    assert text.startswith("I couldn't do that: read file was not allowed.")
