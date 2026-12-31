"""The desktop smoke harness must preserve evidence on legacy Windows consoles."""

from __future__ import annotations

import io
import sys
from pathlib import Path

import pytest

from raiker.app import desktop_smoke


@pytest.mark.parametrize("encoding", ["cp1252", "utf-8"])
def test_startup_failure_preserves_report_and_exit_code(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, encoding: str,
) -> None:
    log = tmp_path / "host.log"
    log.write_bytes(b"startup failed: \x96 invalid UTF-8")
    report = tmp_path / "report.txt"
    output = io.BytesIO()
    console = io.TextIOWrapper(output, encoding=encoding, errors="strict")

    def fail(host: Path, **kwargs: object) -> list[str]:
        raise desktop_smoke.SmokeFailure(f"host exited before it was ready:\n{desktop_smoke._tail(log)}")

    monkeypatch.setattr(desktop_smoke, "run", fail)
    monkeypatch.setattr(sys, "stdout", console)
    assert desktop_smoke.main(["--host", "Raiker.exe", "--report", str(report)]) == 1
    expected = "FAIL host exited before it was ready:\nstartup failed: \ufffd invalid UTF-8\n"
    assert report.read_text(encoding="utf-8") == expected
    assert output.getvalue().decode(encoding).splitlines() == (
        expected.encode(encoding, errors="backslashreplace").decode(encoding).splitlines()
    )
