"""06 §5 — project agent presets on the wire."""

from __future__ import annotations

from typing_extensions import TypedDict


class PresetView(TypedDict):
    preset_id: str
    version: int
    project_id: str
    name: str
    persona_id: str | None
    model_profile: str | None
    model: str | None
    created_at: str


class PresetList(TypedDict):
    presets: list[PresetView]


class SessionPresetSet(TypedDict):
    ok: bool
    session_id: str
    preset: PresetView | None
