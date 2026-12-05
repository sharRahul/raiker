"""06 §3 — message routing rules: exact bindings from a verified sender.

A pairing's route (``routing_mode``, ``target_session_id``) says what a message
does. A sender route says *where* it lands: messages from one verified sender
go to one project and, when set, one conversation in it. Bindings are exact —
one sender, one binding — and are owner configuration stored on the pairing,
inside its revision, so an inbound message can neither pick nor change one.

Resolution is the only place a binding is read, and it is what a receipt
names: which rule chose the destination (``sender`` or ``pairing``) and the
pairing revision it was read from. A binding for a sender who is no longer on
the allowlist, or whose project or conversation is gone, is not used: the
message falls back to the pairing's own route and the receipt says why.
"""

from __future__ import annotations

import json
from typing import Any, Literal

from typing_extensions import TypedDict

from raiker.channels.revision import pairing_revision
from raiker.storage.sqlite import SQLiteStore

MAX_ROUTES = 50


class SenderRoute(TypedDict):
    sender_id: str
    project_id: str
    session_id: str | None


class ResolvedRoute(TypedDict):
    rule: Literal["sender", "pairing"]
    sender_id: str
    project_id: str | None
    session_id: str | None
    revision: str
    reason_code: str | None


def stored_routes(pairing: dict[str, Any]) -> list[SenderRoute]:
    try:
        rows = json.loads(pairing.get("sender_routes_json") or "[]")
    except (TypeError, ValueError):
        return []
    routes: list[SenderRoute] = []
    for row in rows if isinstance(rows, list) else []:
        if isinstance(row, dict) and row.get("sender_id") and row.get("project_id"):
            routes.append({
                "sender_id": str(row["sender_id"]),
                "project_id": str(row["project_id"]),
                "session_id": str(row["session_id"]) if row.get("session_id") else None,
            })
    return routes


def _senders(pairing: dict[str, Any]) -> set[str]:
    try:
        return {str(s) for s in json.loads(pairing.get("sender_allowlist_json") or "[]")}
    except (TypeError, ValueError):
        return set()


def _destination_problem(
    store: SQLiteStore, user_id: str | None, project_id: str, session_id: str | None
) -> str | None:
    project = store.load_project(project_id, user_id) if user_id else None
    if project is None or project.get("is_archived"):
        return "channel_route_project_unknown"
    if session_id is not None:
        session = store.load_session(session_id)
        if session is None or (session.get("user_id") is not None and str(session["user_id"]) != str(user_id)):
            return "channel_route_session_unknown"
        if str(session.get("project_id") or "") != project_id:
            # A conversation outside the chosen project is never a destination.
            return "channel_route_session_outside_project"
    return None


def validate_routes(
    store: SQLiteStore, pairing: dict[str, Any], user_id: str | None, routes: list[dict[str, Any]]
) -> tuple[list[SenderRoute], str | None]:
    """Clean and check the owner's bindings; the first problem refuses them all."""
    if len(routes) > MAX_ROUTES:
        return [], "channel_routes_too_many"
    allowed = _senders(pairing)
    seen: set[str] = set()
    clean: list[SenderRoute] = []
    for row in routes:
        sender = str(row.get("sender_id") or "").strip()
        project = str(row.get("project_id") or "").strip()
        session = str(row.get("session_id") or "").strip() or None
        if not sender or not project:
            return [], "channel_route_incomplete"
        if sender in seen:
            # Exact bindings: two rules for one sender would be ambiguous.
            return [], "channel_route_ambiguous"
        if sender not in allowed:
            return [], "channel_route_sender_not_allowlisted"
        problem = _destination_problem(store, user_id, project, session)
        if problem:
            return [], problem
        seen.add(sender)
        clean.append({"sender_id": sender, "project_id": project, "session_id": session})
    return clean, None


def resolve(store: SQLiteStore, pairing: dict[str, Any], sender_id: str) -> ResolvedRoute:
    """Where a message from ``sender_id`` lands, and which rule decided it."""
    revision = pairing_revision(pairing)
    default_session = str(pairing.get("target_session_id") or "") or None
    fallback: ResolvedRoute = {
        "rule": "pairing", "sender_id": sender_id, "project_id": None,
        "session_id": default_session, "revision": revision, "reason_code": None,
    }
    matches = [route for route in stored_routes(pairing) if route["sender_id"] == sender_id]
    if not matches:
        return fallback
    if len(matches) > 1:
        return {**fallback, "reason_code": "channel_route_ambiguous"}
    if sender_id not in _senders(pairing):
        return {**fallback, "reason_code": "channel_route_sender_revoked"}
    route = matches[0]
    user_id = store.principal_user_id(str(pairing.get("paired_by") or ""))
    problem = _destination_problem(store, user_id, route["project_id"], route["session_id"])
    if problem:
        return {**fallback, "reason_code": problem}
    return {
        "rule": "sender", "sender_id": sender_id, "project_id": route["project_id"],
        "session_id": route["session_id"], "revision": revision, "reason_code": None,
    }
