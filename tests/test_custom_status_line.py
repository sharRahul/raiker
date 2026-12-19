"""A status line from the owner's own command, as Claude Code's statusLine."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from raiker.terminal.custom_status import configured_command, render_custom_status
from raiker.terminal.status_bar import StatusContext


def _configure(ws: Path, command: str, **extra: object) -> None:
    (ws / ".raiker").mkdir(exist_ok=True)
    (ws / ".raiker" / "statusline.json").write_text(
        json.dumps({"statusLine": {"type": "command", "command": command, **extra}}),
        encoding="utf-8",
    )


def test_nothing_configured_keeps_raikers_own_line(tmp_path: Path) -> None:
    assert configured_command(tmp_path) is None
    assert render_custom_status(StatusContext(), tmp_path) is None


def test_the_command_gets_session_json_on_stdin(tmp_path: Path) -> None:
    script = tmp_path / "line.py"
    script.write_text(
        "import json,sys\nd=json.load(sys.stdin)\n"
        "print(d['model']['display_name'], d['context_window']['used_percentage'], d['raiker']['pending_approvals'])\n",
        encoding="utf-8",
    )
    _configure(tmp_path, f'"{sys.executable}" "{script}"', padding=2)
    ctx = StatusContext(model="gpt-test", context_used=50, context_max=200, approvals=3)
    assert render_custom_status(ctx, tmp_path) == "  gpt-test 25 3"


def test_a_failing_or_silent_command_falls_back(tmp_path: Path) -> None:
    _configure(tmp_path, f'"{sys.executable}" -c "import sys; sys.exit(1)"')
    assert render_custom_status(StatusContext(), tmp_path) is None
    _configure(tmp_path, f'"{sys.executable}" -c "pass"')
    assert render_custom_status(StatusContext(), tmp_path) is None


def test_a_slow_command_times_out(tmp_path: Path) -> None:
    _configure(tmp_path, f'"{sys.executable}" -c "import time; time.sleep(5)"')
    assert render_custom_status(StatusContext(), tmp_path) is None


def test_output_is_bounded(tmp_path: Path) -> None:
    _configure(
        tmp_path, f'"{sys.executable}" -c "print(\'x\' * 1000); [print(i) for i in range(9)]"'
    )
    out = render_custom_status(StatusContext(), tmp_path)
    assert out is not None
    lines = out.split("\n")
    assert len(lines) == 3 and len(lines[0]) == 400
