# SPDX-License-Identifier: Apache-2.0
"""Windows' own programs are started by full path, never found by name."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from raiker.execution.windows_system import system_program

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows programs")
def test_taskkill_is_the_one_in_the_system_folder(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SYSTEMROOT", r"C:\somewhere-else")
    found = Path(system_program("taskkill.exe"))
    assert found.is_absolute() and found.is_file()
    assert "somewhere-else" not in str(found)


def test_no_module_starts_taskkill_by_name() -> None:
    named = [
        str(path.relative_to(ROOT))
        for path in (ROOT / "raiker").rglob("*.py")
        if '["taskkill"' in path.read_text(encoding="utf-8")
    ]
    assert named == []
