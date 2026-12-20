"""A6 — models other agents on this computer are set to use.

Reads Codex's and Claude Code's own settings files and says which provider and
model each is set to, and whether a key for it is present. It reads no key's
value and copies nothing: the owner still pastes a key into Raiker's encrypted
store, so a key never moves between apps without them doing it.
"""

from __future__ import annotations

import json
import os
import tomllib
from pathlib import Path
from typing import Any

_CLAUDE_ALIASES = {"opus", "sonnet", "haiku", "default", "opusplan"}


def _read_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _codex(home: Path) -> dict[str, Any] | None:
    try:
        config = tomllib.loads((home / ".codex" / "config.toml").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    model = config.get("model")
    if not isinstance(model, str) or not model.strip():
        return None
    provider = config.get("model_provider", "openai")
    provider = provider if isinstance(provider, str) and provider else "openai"
    auth = _read_json(home / ".codex" / "auth.json")
    key_found = bool(auth.get("OPENAI_API_KEY")) or bool(os.environ.get("OPENAI_API_KEY"))
    return {
        "source": "codex",
        "source_label": "Codex",
        "provider": provider,
        "model": model.strip(),
        "key_found": key_found,
    }


def _claude_code(home: Path) -> dict[str, Any] | None:
    settings = _read_json(home / ".claude" / "settings.json")
    raw_env = settings.get("env")
    env: dict[str, Any] = raw_env if isinstance(raw_env, dict) else {}
    model = settings.get("model") or env.get("ANTHROPIC_MODEL")
    if not isinstance(model, str) or not model.strip():
        return None
    model = model.strip()
    key_found = bool(env.get("ANTHROPIC_API_KEY")) or bool(os.environ.get("ANTHROPIC_API_KEY"))
    return {
        "source": "claude_code",
        "source_label": "Claude Code",
        "provider": "anthropic",
        # An alias ("sonnet") names a family, not a model: the picker chooses.
        "model": "" if model.lower() in _CLAUDE_ALIASES else model,
        "key_found": key_found,
    }


def importable_models(home: Path | None = None) -> list[dict[str, Any]]:
    root = home if home is not None else Path.home()
    return [found for found in (_codex(root), _claude_code(root)) if found is not None]
