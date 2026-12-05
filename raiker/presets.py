"""06 §5 — project agent presets: a named, versioned way to start a conversation.

A preset belongs to one project and names a persona (instructions, default
model, tool ceiling) and/or a model. Each edit writes a new version; a
conversation records the version it was set to, so a later edit changes only
conversations switched to it again.

A preset grants nothing. It has no tool, grant or data-scope field, and a
persona's tool ceiling only ever narrows a turn. Whatever the owner has since
revoked stays revoked for a turn sent under an old preset, because policy is
read at the turn, not copied into the preset. A preset cannot be used outside
its project: a conversation in another project is refused, and a turn in a
conversation that has moved project leaves the preset unapplied.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from raiker.contracts.ids import new_id, utc_now


class PresetError(ValueError):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class Preset:
    preset_id: str
    version: int
    project_id: str
    name: str
    persona_id: str | None
    model_profile: str | None
    model: str | None
    created_at: str

    def view(self) -> dict[str, Any]:
        return {
            "preset_id": self.preset_id, "version": self.version, "project_id": self.project_id,
            "name": self.name, "persona_id": self.persona_id, "model_profile": self.model_profile,
            "model": self.model, "created_at": self.created_at,
        }


def _row(row: Any) -> Preset:
    return Preset(
        preset_id=str(row["preset_id"]), version=int(row["version"]), project_id=str(row["project_id"]),
        name=str(row["name"]), persona_id=row["persona_id"], model_profile=row["model_profile"],
        model=row["model"], created_at=str(row["created_at"]),
    )


def _clean(store: Any, user_id: str, fields: dict[str, Any]) -> dict[str, Any]:
    name = " ".join(str(fields.get("name") or "").split())
    if not name or len(name) > 80:
        raise PresetError("preset_name_invalid")
    persona_id = (fields.get("persona_id") or "").strip() or None
    profile = (fields.get("model_profile") or "").strip() or None
    model = (fields.get("model") or "").strip() or None
    if (profile is None) != (model is None):
        raise PresetError("preset_model_pair_required")
    if persona_id is None and profile is None:
        raise PresetError("preset_empty")
    if persona_id is not None:
        from raiker import personas

        if personas.get_persona(store, user_id, persona_id) is None:
            raise PresetError("unknown_persona")
    return {"name": name, "persona_id": persona_id, "model_profile": profile, "model": model}


def _write(store: Any, user_id: str, project_id: str, preset_id: str, version: int, f: dict[str, Any]) -> Preset:
    with store.connect() as connection:
        connection.execute(
            """INSERT INTO agent_presets
               (preset_id, version, user_id, project_id, name, persona_id, model_profile, model, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (preset_id, version, user_id, project_id, f["name"], f["persona_id"], f["model_profile"], f["model"], utc_now()),
        )
    found = get_preset(store, user_id, preset_id)
    assert found is not None
    return found


def create_preset(store: Any, user_id: str, project_id: str, fields: dict[str, Any]) -> Preset:
    project = store.load_project(project_id, user_id)
    if project is None or project.get("is_archived"):
        raise PresetError("unknown_project")
    return _write(store, user_id, project_id, new_id("pst_"), 1, _clean(store, user_id, fields))


def update_preset(store: Any, user_id: str, preset_id: str, fields: dict[str, Any]) -> Preset:
    current = get_preset(store, user_id, preset_id)
    if current is None:
        raise PresetError("unknown_preset")
    return _write(store, user_id, current.project_id, preset_id, current.version + 1, _clean(store, user_id, fields))


def get_preset(store: Any, user_id: str, preset_id: str, version: int | None = None) -> Preset | None:
    with store.connect() as connection:
        row = connection.execute(
            "SELECT * FROM agent_presets WHERE user_id = ? AND preset_id = ? AND archived = 0"
            + (" AND version = ?" if version is not None else "")
            + " ORDER BY version DESC LIMIT 1",
            (user_id, preset_id, version) if version is not None else (user_id, preset_id),
        ).fetchone()
    return _row(row) if row else None


def list_presets(store: Any, user_id: str, project_id: str) -> list[Preset]:
    with store.connect() as connection:
        rows = connection.execute(
            """SELECT p.* FROM agent_presets p
               JOIN (SELECT preset_id, MAX(version) AS v FROM agent_presets
                     WHERE user_id = ? AND project_id = ? AND archived = 0 GROUP BY preset_id) latest
               ON p.preset_id = latest.preset_id AND p.version = latest.v
               ORDER BY lower(p.name)""",
            (user_id, project_id),
        ).fetchall()
    return [_row(row) for row in rows]


def set_session_preset(store: Any, user_id: str, session_id: str, preset_id: str | None) -> Preset | None:
    """Switch a conversation's preset (or clear it). Affects its future turns only."""
    session = store.load_session(session_id)
    if session is None or (session.get("user_id") is not None and str(session["user_id"]) != user_id):
        raise PresetError("session_not_found")
    preset = None
    if preset_id:
        preset = get_preset(store, user_id, preset_id)
        if preset is None:
            raise PresetError("unknown_preset")
        if str(session.get("project_id") or "") != preset.project_id:
            raise PresetError("preset_outside_project")
    with store.connect() as connection:
        connection.execute(
            "UPDATE sessions SET preset_id = ?, preset_version = ? WHERE session_id = ?",
            (preset.preset_id if preset else None, preset.version if preset else None, session_id),
        )
    return preset


def session_preset(store: Any, user_id: str, session: dict[str, Any]) -> Preset | None:
    """The exact version a conversation recorded, if still in its project."""
    preset_id = session.get("preset_id")
    if not preset_id:
        return None
    preset = get_preset(store, user_id, str(preset_id), int(session.get("preset_version") or 0) or None)
    if preset is None or str(session.get("project_id") or "") != preset.project_id:
        return None
    return preset
