"""06 §2 — Save as a skill: a procedure drafted from one settled turn.

A draft is a ``skill_candidates`` row waiting in Memory › Suggestions. It is
never offered to a turn: nothing is installed until the owner approves it, and
approval publishes it through ``SkillsService.build_skill`` — the same contract
an authored skill meets. A rejected draft stays a rejected row and is never
installed. A skill is instructions only, so publishing grants no tool: the
tools the turn used are listed in the text for reference, and each still asks
exactly as it does today.

An Incognito conversation leaves nothing durable, so it cannot be drafted
from; nor can a turn still running, or one whose text looks like it holds a
key or password.
"""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING, Any

from raiker.contracts.ids import new_id, utc_now
from raiker.contracts.models import SkillCandidate
from raiker.control.dtos import ControlResult
from raiker.memory.policy import MemorySensitivity, classify_memory_sensitivity

if TYPE_CHECKING:
    from raiker.skills.service import SkillsService

PROVENANCE = "turn_draft"
_SETTLED = {"completed"}
_MAX_BODY = 8_000
_SECRETS = {MemorySensitivity.CREDENTIAL_LIKE, MemorySensitivity.SECRET_LIKE}


def _slug(text: str, taken: set[str]) -> str:
    words = re.findall(r"[a-z0-9]+", text.lower())[:6]
    base = "-".join(words)[:56].strip("-") or "procedure"
    if not base[0].isalnum():
        base = f"p{base}"
    name, n = base, 2
    while name in taken:
        name = f"{base}-{n}"
        n += 1
    return name


def _body(prompt: str, summary: str, tools: list[str]) -> str:
    parts = ["## When to use", prompt.strip(), "", "## What worked", summary.strip() or "(Describe the steps.)"]
    if tools:
        parts += [
            "",
            "## Tools it used",
            "Named for reference only. This skill grants no tool; each still asks as it does today.",
            *[f"- {tool}" for tool in tools],
        ]
    return "\n".join(parts)[:_MAX_BODY]


def _view(row: dict[str, Any]) -> dict[str, Any]:
    workflow = json.loads(row["source_workflow_json"] or "{}")
    return {
        "candidate_id": row["candidate_id"],
        "name": row["name"],
        "description": row["description"],
        "body": str(workflow.get("body", "")),
        "session_id": workflow.get("session_id"),
        "turn_id": workflow.get("turn_id"),
        "suggested_tools": json.loads(row["suggested_tools_json"] or "[]"),
        "status": row["status"],
        "skill_id": workflow.get("skill_id"),
        "created_at": row["created_at"],
    }


def draft_from_turn(
    service: SkillsService, acting_principal_id: str | None, session_id: str, turn_id: str
) -> ControlResult:
    principal_id, err = service._human(acting_principal_id)
    if principal_id is None:
        return ControlResult(ok=False, reason_code=err)
    store = service._store
    session = store.load_session(session_id)
    user_id = store.principal_user_id(principal_id)
    if session is None or (session.get("user_id") is not None and str(session["user_id"]) != user_id):
        return ControlResult(ok=False, reason_code="session_not_found")
    if session.get("incognito"):
        return ControlResult(ok=False, reason_code="incognito_conversation")
    turn = store.load_turn(turn_id)
    if turn is None or turn.get("session_id") != session_id:
        return ControlResult(ok=False, reason_code="turn_not_found")
    if turn.get("status") not in _SETTLED:
        return ControlResult(ok=False, reason_code="turn_not_settled")
    prompt = str(turn.get("prompt_text") or "")
    summary = str(turn.get("summary") or "")
    if classify_memory_sensitivity(f"{prompt} {summary}") in _SECRETS:
        return ControlResult(ok=False, reason_code="skill_draft_secret_like")
    for row in store.list_skill_candidates(status="proposed", limit=500):
        workflow = json.loads(row["source_workflow_json"] or "{}")
        if row["provenance"] == PROVENANCE and workflow.get("turn_id") == turn_id:
            return ControlResult(ok=True, data={"draft": _view(row)})
    tools = store.turn_tool_names(turn_id)
    taken = {str(skill["name"]) for skill in store.list_skills(principal_id)}
    first = " ".join(prompt.split())
    candidate = SkillCandidate(
        candidate_id=new_id("skc_"),
        name=_slug(first, taken),
        description=(f"Drafted from a conversation: {first}"[:200]).rstrip(),
        source_workflow_json=json.dumps(
            {"session_id": session_id, "turn_id": turn_id, "body": _body(prompt, summary, tools)}, sort_keys=True
        ),
        suggested_tools_json=json.dumps(tools),
        provenance=PROVENANCE,
        status="proposed",
        created_by=principal_id,
        created_at=utc_now(),
    )
    store.insert_skill_candidate(candidate)
    saved = store.get_skill_candidate(candidate.candidate_id)
    if saved is None:
        return ControlResult(ok=False, reason_code="skill_draft_not_saved")
    return ControlResult(ok=True, data={"draft": _view(saved)})


def list_drafts(service: SkillsService, acting_principal_id: str | None) -> ControlResult:
    principal_id, err = service._human(acting_principal_id)
    if principal_id is None:
        return ControlResult(ok=False, reason_code=err)
    rows = [
        row for row in service._store.list_skill_candidates(status="proposed", limit=200)
        if row["provenance"] == PROVENANCE and row["created_by"] == principal_id
    ]
    return ControlResult(ok=True, data={"drafts": [_view(row) for row in rows]})


def decide_draft(
    service: SkillsService,
    acting_principal_id: str | None,
    candidate_id: str,
    *,
    decision: str,
    name: str | None = None,
    description: str | None = None,
    body: str | None = None,
) -> ControlResult:
    principal_id, err = service._human(acting_principal_id)
    if principal_id is None:
        return ControlResult(ok=False, reason_code=err)
    store = service._store
    row = store.get_skill_candidate(candidate_id)
    if row is None or row["provenance"] != PROVENANCE or row["created_by"] != principal_id:
        return ControlResult(ok=False, reason_code="skill_draft_not_found")
    if row["status"] != "proposed":
        return ControlResult(ok=False, reason_code="skill_draft_already_decided")
    draft = _view(row)
    final_name = (name if name is not None else draft["name"]).strip().lower()
    final_description = description if description is not None else draft["description"]
    final_body = body if body is not None else draft["body"]
    workflow = {"session_id": draft["session_id"], "turn_id": draft["turn_id"], "body": final_body}
    if decision == "rejected":
        store.settle_skill_candidate(
            candidate_id, status="rejected", name=final_name or draft["name"],
            description=final_description, source_workflow_json=json.dumps(workflow, sort_keys=True),
        )
        return ControlResult(ok=True, data={"candidate_id": candidate_id, "status": "rejected", "skill_id": None})
    if decision != "approved":
        return ControlResult(ok=False, reason_code="invalid_decision")
    if classify_memory_sensitivity(f"{final_description} {final_body}") in _SECRETS:
        return ControlResult(ok=False, reason_code="skill_draft_secret_like")
    # An approved draft never replaces a skill the owner already has.
    if store.get_skill_by_name(principal_id, final_name) is not None:
        return ControlResult(ok=False, reason_code="skill_name_taken")
    built = service.build_skill(principal_id, final_name, final_description, final_body)
    if not built.ok:
        return built
    workflow["skill_id"] = str(built.data.get("skill_id", ""))
    store.settle_skill_candidate(
        candidate_id, status="published", name=final_name, description=final_description,
        source_workflow_json=json.dumps(workflow, sort_keys=True),
    )
    return ControlResult(
        ok=True, data={"candidate_id": candidate_id, "status": "published", "skill_id": workflow["skill_id"]}
    )
