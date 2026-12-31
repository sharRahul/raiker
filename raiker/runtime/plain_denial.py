"""The sentence a turn ends with when every action it tried was refused.

The reason codes stay in the event log and the turn's evidence; the owner
reads what was off and where to change it, not ``disabled_by_capability_gate``.
"""

from __future__ import annotations

from collections.abc import Sequence

#: What each tool does, in the words Permissions uses.
_TOOL_WORDS: dict[str, str] = {
    "shell": "running commands",
    "process": "running programs",
    "write_file": "writing files",
    "edit_file": "editing files",
    "apply_patch": "applying patches",
    "web_fetch": "reading web pages",
    "web_search": "searching the web",
    "memory_write": "saving memories",
    "git_commit": "committing with git",
    "git_push": "pushing to GitHub",
}

#: Reasons with a plainer sentence than the code. Anything unlisted is named
#: generically rather than printed raw.
_REASON_WORDS: dict[str, str] = {
    "disabled_by_capability_gate": "is turned off in Permissions",
    "denied_by_decision_mode": "is set to Never in Permissions",
    "policy_hard_deny": "is not allowed by your rules",
    "tool_not_in_toolset": "is outside the toolset chosen for this turn; choose another under Tools",
}


def plain_denial(tool_names: Sequence[str], reasons: Sequence[str]) -> str:
    """One owner-facing sentence for a turn whose every action was refused."""
    actions = list(
        dict.fromkeys(_TOOL_WORDS.get(name, name.replace("_", " ")) for name in tool_names)
    )
    what = " and ".join(actions) if actions else "that"
    why = next((_REASON_WORDS[reason] for reason in reasons if reason in _REASON_WORDS), None)
    if why is not None:
        where = " Turn it on there, then ask again." if "turned off" in why else ""
        return f"I couldn't do that: {what} {why}.{where}"
    return f"I couldn't do that: {what} was not allowed. Approvals and the audit log show why."
