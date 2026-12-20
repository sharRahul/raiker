# SPDX-License-Identifier: Apache-2.0
"""Choose a project's test command and read its output as structured results.

``run_tests`` runs through ``run_command`` (the same grant, allowlist and
sandbox), so this module only decides what to run and how to read what came
back: pytest, and the Jest and Vitest runners ``npm test`` usually calls.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

MAX_FAILURES = 50
TAIL_CHARS = 4000

_PYTEST_FAILED = re.compile(r"^(?:FAILED|ERROR) (\S+)(?: - (.*))?$")
_PYTEST_COUNT = re.compile(r"(\d+) (passed|failed|errors?|skipped|xfailed|xpassed)")
_JS_FAIL_FILE = re.compile(r"^\s*(?:FAIL|×|✗|❯)\s+(\S+\.(?:[cm]?[jt]sx?|svelte|vue))")
_JS_FAILED_TEST = re.compile(r"^\s*(?:●|×|✗|FAIL)\s+(.+?)\s*$")
_JS_TESTS_LINE = re.compile(r"^\s*Tests:?\s+(.*)$")
_JS_COUNT = re.compile(r"(\d+) (passed|failed|skipped|todo)")


def default_test_command(folder: Path) -> str | None:
    """The project's own test command, from the files in ``folder``."""
    if any(
        (folder / name).is_file()
        for name in ("pytest.ini", "pyproject.toml", "setup.cfg", "tox.ini", "conftest.py")
    ):
        return "python -m pytest -q"
    package = folder / "package.json"
    if package.is_file():
        try:
            scripts = json.loads(package.read_text(encoding="utf-8")).get("scripts") or {}
        except (OSError, ValueError):
            scripts = {}
        if isinstance(scripts, dict) and scripts.get("test"):
            return "npm test --silent"
    if (folder / "tests").is_dir():
        return "python -m pytest -q"
    return None


def parse_test_output(output: str) -> dict[str, Any]:
    """Counts and failing tests found in pytest, Jest or Vitest output."""
    counts: dict[str, int] = {}
    failures: list[dict[str, str]] = []
    seen: set[str] = set()
    runner = None
    for raw in output.splitlines():
        line = raw.rstrip()
        match = _PYTEST_FAILED.match(line.strip())
        if match:
            runner = "pytest"
            test = match.group(1)
            if test not in seen and len(failures) < MAX_FAILURES:
                seen.add(test)
                failures.append({"test": test, "message": (match.group(2) or "").strip()[:500]})
            continue
        stripped = line.strip().strip("=").strip()
        if re.search(r"\b(passed|failed)\b.* in [\d.]+s", stripped) or re.fullmatch(
            r"(\d+ \w+(, )?)+( in [\d.]+s)?", stripped
        ):
            runner = runner or "pytest"
            counts = {kind: int(n) for n, kind in _PYTEST_COUNT.findall(stripped)} or counts
            continue
        tests_line = _JS_TESTS_LINE.match(line)
        if tests_line:
            runner = "js"
            counts = {kind: int(n) for n, kind in _JS_COUNT.findall(tests_line.group(1))} or counts
            continue
        js_file = _JS_FAIL_FILE.match(line)
        if js_file and js_file.group(1) not in seen and len(failures) < MAX_FAILURES:
            runner = runner or "js"
            seen.add(js_file.group(1))
            failures.append({"test": js_file.group(1), "message": ""})
            continue
        if runner == "js" and line.lstrip().startswith("●"):
            name = _JS_FAILED_TEST.match(line)
            if name and name.group(1) not in seen and len(failures) < MAX_FAILURES:
                seen.add(name.group(1))
                failures.append({"test": name.group(1), "message": ""})
    failed = counts.get("failed", 0) + counts.get("error", 0) + counts.get("errors", 0)
    return {
        "runner": runner,
        "passed": counts.get("passed", 0),
        "failed": failed or (len(failures) if not counts else 0),
        "skipped": counts.get("skipped", 0),
        "failures": failures,
    }
