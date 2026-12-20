"""Output styles, as in Claude Code: built-in styles and the owner's own files."""

from __future__ import annotations

from pathlib import Path

from raiker.runtime.output_styles import (
    BUILT_IN,
    all_styles,
    custom_styles,
    find_style,
    style_prompt,
)


def test_the_built_in_styles_match_claude_codes() -> None:
    assert [style.name for style in BUILT_IN] == ["Concise", "Explanatory", "Learning", "Proactive"]


def test_the_default_adds_nothing(tmp_path: Path) -> None:
    assert style_prompt(tmp_path, "default") is None
    assert style_prompt(tmp_path, "") is None
    assert style_prompt(tmp_path, "no-such-style") is None


def test_a_style_shapes_answers_and_says_it_grants_nothing(tmp_path: Path) -> None:
    text = style_prompt(tmp_path, "learning")
    assert text is not None
    assert "TODO(human)" in text
    assert "grants no tool, folder or approval" in text


def test_the_owners_own_styles_are_read_from_the_workspace(tmp_path: Path) -> None:
    folder = tmp_path / ".raiker" / "output-styles"
    folder.mkdir(parents=True)
    (folder / "pirate.md").write_text(
        "---\nname: Pirate\ndescription: Talks like a pirate\n---\nAnswer like a pirate.\n",
        encoding="utf-8",
    )
    (folder / "concise.md").write_text("A custom style may not replace a built-in one.")
    (folder / "empty.md").write_text("---\nname: Empty\n---\n")
    (folder / "Bad Name.md").write_text("Not a valid id.")
    (folder / "huge.md").write_text("x" * 20_000)
    styles = custom_styles(tmp_path)
    assert [style.id for style in styles] == ["concise", "pirate"]
    pirate = find_style(tmp_path, "pirate")
    assert pirate is not None and pirate.name == "Pirate" and pirate.source == "custom"
    assert [s.id for s in all_styles(tmp_path)].count("concise") == 1
    prompt = style_prompt(tmp_path, "pirate")
    assert prompt is not None and prompt.endswith("Answer like a pirate.")


def test_the_settings_route_keeps_only_a_style_that_exists(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    from raiker.api.app import create_app
    from raiker.api.routes_settings import load_output_style
    from raiker.cli.principal_resolver import bootstrap_owner

    principal = bootstrap_owner("owner", "Owner", workspace_root=tmp_path)
    client = TestClient(create_app(tmp_path))
    token = client.post("/api/auth/session", json={"as_principal": None}).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    put = lambda value: client.put(  # noqa: E731
        "/api/settings", json={"settings": {"chat.output_style": value}}, headers=headers
    )
    assert put("missing").status_code == 422
    assert put("explanatory").status_code == 200
    listed = client.get("/api/settings/output-styles", headers=headers).json()
    assert listed["selected"] == "explanatory"
    assert [s["id"] for s in listed["styles"]][:4] == [
        "concise",
        "explanatory",
        "learning",
        "proactive",
    ]
    owner_id = principal.principal_id if hasattr(principal, "principal_id") else str(principal)
    assert load_output_style(tmp_path, owner_id) in {"explanatory", "default"}
