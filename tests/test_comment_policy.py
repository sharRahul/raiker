"""Comments say what the code does, in words a new reader can follow.

A tracking ID, a document name or another product's name means nothing to someone
who has only the file in front of them, and it goes stale when the tracker, the
document or the product changes. How a bug was found belongs in the commit.

Only comments are held to this. A name the code itself uses — a provider ID, a
migration ID, a header, a test title — stays, and so does one quoted in backticks,
because that is the value the code reads.
"""

from __future__ import annotations

import io
import re
import subprocess
import tokenize
from pathlib import Path

import pytest

from scripts.measure_loc import classify

ROOT = Path(__file__).resolve().parents[1]
_SUFFIXES = {".py", ".ts", ".svelte", ".css", ".mjs", ".cjs", ".rs", ".sh", ".yml", ".yaml", ".toml"}
#: The one document a comment may name: the file that script writes.
_ALLOWED = {("scripts/api_contract.py", "docs/architecture/API_CONTRACT_INVENTORY.md")}

_CHRONOLOGY = re.compile(r"\bfound live\b|\bfound by the\b", re.IGNORECASE)
_TRACKING_ID = re.compile(
    r"\b(?:BUG|FIXED|GCR|DEC|DIST|DESK|TOOL|MEM|QUI|REM|NEW|RT|RU|RR|UX|OPT|ADR|CR|CI|GEP|ADD|SB|AG|IN|DW|BR"
    r"|COMPOSER|FIRST|RAIKER|ENV-DECISION)(?:-[A-Z]+)*-[A-Z]?\d{1,4}[A-Za-z]?\b"
)
_DOCUMENT = re.compile(r"\bdocs/[\w./-]+\.md\b|\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+\.md\b")
_PRODUCT = re.compile(r"\b(?:Claude|Anthropic|OpenAI|ChatGPT|Codex|Perplexity|OpenCode|Hermes|OpenClaw|DeepSeek)\b")
_QUOTED = re.compile(r"``[^`]*``|`[^`]*`|\"[^\"\n]*\"")


def _python_comments(source: str) -> list[tuple[int, str]]:
    """Comments, plus any string that stands alone as a statement (a docstring)."""
    found: list[tuple[int, str]] = []
    starts_statement = True
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type == tokenize.COMMENT or (token.type == tokenize.STRING and starts_statement):
            found += [(token.start[0] + n, line) for n, line in enumerate(token.string.split("\n"))]
        if token.type not in (tokenize.COMMENT, tokenize.NL):
            starts_statement = token.type in (tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT)
    return found


_COMMENT_LINE = re.compile(r"\s*(?://|/\*|\*(?:\s|$|/)|<!--)")
_HASH_LINE = re.compile(r"\s*#(?!!)")


def _comments(path: str, source: str) -> list[tuple[int, str]]:
    if path.endswith(".py"):
        return _python_comments(source)
    pattern = _HASH_LINE if path.endswith((".sh", ".yml", ".yaml", ".toml")) else _COMMENT_LINE
    return [(n, line) for n, line in enumerate(source.splitlines(), 1) if pattern.match(line)]


def _problem(path: str, line: str) -> str | None:
    if _TRACKING_ID.search(line):
        return "tracking ID"
    document = _DOCUMENT.search(line)
    if document and (path, document[0]) not in _ALLOWED:
        return "document name"
    if _PRODUCT.search(_QUOTED.sub("", line)):
        return "product name"
    if classify(path) == "production" and _CHRONOLOGY.search(line):
        return "how a bug was found"
    return None


def _code_files() -> list[str]:
    listed = subprocess.run(
        ["git", "ls-files"], cwd=ROOT, check=True, capture_output=True, text=True
    ).stdout.splitlines()
    return [p for p in listed if Path(p).suffix in _SUFFIXES and "/generated/" not in p and (ROOT / p).is_file()]


def test_comments_carry_no_ids_document_names_or_product_names() -> None:
    files = _code_files()
    # An empty list would pass vacuously; the listing must still see the code.
    assert {"raiker/api/app.py", "web/src/lib/api.ts", "desktop/src/main.ts"} <= set(files)
    offenders = []
    for path in files:
        for number, line in _comments(path, (ROOT / path).read_text(encoding="utf-8")):
            if problem := _problem(path, line):
                offenders.append(f"{path}:{number}: {problem}: {line.strip()}")
    assert offenders == [], "\n".join(offenders)


@pytest.mark.parametrize(
    ("line", "problem"),
    [
        ("# " + "BUG" + "-12: retry once", "tracking ID"),
        ("// see docs/" + "plans/NOTES.md", "document name"),
        ("# the shape " + "Claude" + " uses", "product name"),
        ("# retry once, because the first dial can race the server", None),
        ("# reads `ANTHROPIC_API_KEY` for `anthropic-hosted`", None),
        ("# the text is UTF-8 and the digest is SHA-256", None),
    ],
)
def test_the_rule_tells_a_reference_from_an_explanation(line: str, problem: str | None) -> None:
    assert _problem("raiker/example.py", line) == problem


def test_a_string_the_code_uses_is_not_a_comment() -> None:
    source = 'x = "' + "BUG" + '-1"\n\n\ndef f():\n    """Say what it does."""\n    return x  # plain\n'
    assert [text for _, text in _python_comments(source)] == ['"""Say what it does."""', "# plain"]
