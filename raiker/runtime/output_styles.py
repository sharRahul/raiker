"""Output styles: how Raiker answers, as Claude Code's output styles.

An output style sets the agent's role, tone and answer format for every turn.
Raiker ships four, as Claude Code does besides its default — Concise,
Explanatory, Learning and Proactive — and reads the owner's own from
``.raiker/output-styles/*.md`` in the workspace: Markdown with optional
``name`` and ``description`` frontmatter, whose body is the style.

A style is guidance about answers. It grants nothing: no tool, no folder, no
approval. Its text is bounded and sent as the owner's style preference, after
the product's own rules, so it can never stand in for them.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

OUTPUT_STYLE_SETTING = "chat.output_style"
DEFAULT_STYLE = "default"
CUSTOM_DIR = ".raiker/output-styles"
MAX_STYLE_CHARS = 4_000
MAX_STYLE_BYTES = 16_384
MAX_CUSTOM_STYLES = 50

_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


@dataclass(frozen=True)
class OutputStyle:
    id: str
    name: str
    description: str
    source: str  # "built_in" | "custom"
    text: str


BUILT_IN: tuple[OutputStyle, ...] = (
    OutputStyle(
        "concise",
        "Concise",
        "Short answers: the result first, no preamble.",
        "built_in",
        "Answer in as few words as the question allows. Lead with the result. Skip "
        "preamble, recaps and offers of further help. Use a list only when the content "
        "is a list.",
    ),
    OutputStyle(
        "explanatory",
        "Explanatory",
        "Explains the choices it makes, with short insights along the way.",
        "built_in",
        "While working, explain the reasoning behind your choices and what the owner "
        "could learn from them. Add short 'Insight' notes about the code, the domain or "
        "the trade-offs where they help understanding, without slowing the task.",
    ),
    OutputStyle(
        "learning",
        "Learning",
        "Teaches as it goes and leaves small parts for you to write.",
        "built_in",
        "Work as a teacher. Explain what you are doing and why. Where a small, "
        "meaningful piece of code would teach the owner something, leave it for them "
        "to write, marked TODO(human), and say what it should do.",
    ),
    OutputStyle(
        "proactive",
        "Proactive",
        "Carries on to the obvious next step and says what it did.",
        "built_in",
        "When the next step is clear and within what you were asked, take it rather "
        "than asking, then say what you did. Ask only when a choice is genuinely the "
        "owner's to make.",
    ),
)


def _frontmatter(text: str) -> tuple[dict[str, str], str]:
    if not text.startswith("---"):
        return {}, text
    end = text.find("\n---", 3)
    if end == -1:
        return {}, text
    fields: dict[str, str] = {}
    for line in text[3:end].splitlines():
        key, sep, value = line.partition(":")
        if sep:
            fields[key.strip().lower()] = value.strip().strip("\"'")
    return fields, text[end + 4 :].lstrip("\n")


def custom_styles(workspace: str | Path) -> list[OutputStyle]:
    """The owner's styles in ``.raiker/output-styles``, by file name."""
    folder = Path(workspace) / CUSTOM_DIR
    if not folder.is_dir():
        return []
    found: list[OutputStyle] = []
    for path in sorted(folder.glob("*.md"))[:MAX_CUSTOM_STYLES]:
        style_id = path.stem.lower()
        if not _ID.match(style_id) or path.is_symlink():
            continue
        try:
            raw = path.read_bytes()
        except OSError:
            continue
        if len(raw) > MAX_STYLE_BYTES:
            continue
        fields, body = _frontmatter(raw.decode("utf-8", errors="replace"))
        body = body.strip()[:MAX_STYLE_CHARS]
        if not body:
            continue
        found.append(
            OutputStyle(
                style_id,
                (fields.get("name") or path.stem)[:80],
                (fields.get("description") or "")[:200],
                "custom",
                body,
            )
        )
    return found


def all_styles(workspace: str | Path) -> list[OutputStyle]:
    """Built-in styles, then the owner's. A custom style may not reuse a built-in id."""
    taken = {style.id for style in BUILT_IN} | {DEFAULT_STYLE}
    return [*BUILT_IN, *(style for style in custom_styles(workspace) if style.id not in taken)]


def find_style(workspace: str | Path, style_id: str | None) -> OutputStyle | None:
    if not style_id or style_id == DEFAULT_STYLE:
        return None
    return next((style for style in all_styles(workspace) if style.id == style_id), None)


def style_prompt(workspace: str | Path, style_id: str | None) -> str | None:
    """The system text for a chosen style, or None for the default."""
    style = find_style(workspace, style_id)
    if style is None:
        return None
    return (
        f"Output style chosen by the owner: {style.name}. It shapes how you answer, "
        "never what you may do; it grants no tool, folder or approval, and the rules "
        "above still apply.\n\n" + style.text
    )
