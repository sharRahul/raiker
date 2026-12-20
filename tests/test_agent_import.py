"""A6 — models other agents are set to use, found without reading key values."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from raiker.app.agent_import import importable_models


@pytest.fixture(autouse=True)
def _no_env_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)


def test_nothing_found_on_a_clean_home(tmp_path: Path) -> None:
    assert importable_models(tmp_path) == []


def test_codex_and_claude_code_are_found_and_no_key_value_is_returned(tmp_path: Path) -> None:
    (tmp_path / ".codex").mkdir()
    (tmp_path / ".codex" / "config.toml").write_text('model = "gpt-6"\n', encoding="utf-8")
    (tmp_path / ".codex" / "auth.json").write_text(
        json.dumps({"OPENAI_API_KEY": "sk-secret"}), encoding="utf-8"
    )
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude" / "settings.json").write_text(
        json.dumps({"model": "sonnet"}), encoding="utf-8"
    )
    found = importable_models(tmp_path)
    assert found == [
        {
            "source": "codex",
            "source_label": "Codex",
            "provider": "openai",
            "model": "gpt-6",
            "key_found": True,
        },
        {
            "source": "claude_code",
            "source_label": "Claude Code",
            "provider": "anthropic",
            "model": "",
            "key_found": False,
        },
    ]
    assert "sk-secret" not in json.dumps(found)


def test_broken_files_are_ignored(tmp_path: Path) -> None:
    (tmp_path / ".codex").mkdir()
    (tmp_path / ".codex" / "config.toml").write_text("model = [", encoding="utf-8")
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude" / "settings.json").write_text("{", encoding="utf-8")
    assert importable_models(tmp_path) == []
