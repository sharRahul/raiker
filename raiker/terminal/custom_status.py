"""A status line from the owner's own command, as Claude Code's ``statusLine``.

Configured in ``.raiker/statusline.json`` in the workspace::

    {"statusLine": {"type": "command", "command": "~/.raiker/statusline.sh", "padding": 0}}

The command receives the session's details as JSON on stdin and Raiker shows
what it prints, as Claude Code does. The file lives in ``.raiker``, which the
agent cannot write, and is not one that travels with a repository, so the
command is always one the owner put there. It runs with a short timeout and its
output is bounded; a command that fails, times out or prints nothing leaves
Raiker's own status line in place.
"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
from pathlib import Path
from typing import Any

from raiker.terminal.status_bar import StatusContext

CONFIG_FILE = ".raiker/statusline.json"
TIMEOUT_SECONDS = 2.0
MAX_LINES = 3
MAX_CHARS = 400


def configured_command(workspace_root: str | Path) -> tuple[str, int] | None:
    """The owner's status line command and padding, or None when none is set."""
    path = Path(workspace_root) / CONFIG_FILE
    if not path.is_file() or path.is_symlink():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    entry = data.get("statusLine") if isinstance(data, dict) else None
    if not isinstance(entry, dict) or entry.get("type", "command") != "command":
        return None
    command = entry.get("command")
    if not isinstance(command, str) or not command.strip():
        return None
    padding = entry.get("padding", 0)
    return command.strip(), padding if isinstance(padding, int) and 0 <= padding <= 8 else 0


def session_json(ctx: StatusContext, workspace_root: str | Path) -> dict[str, Any]:
    """What the command is given, named as Claude Code names it where Raiker has the fact."""
    percent = round(ctx.context_used * 100 / ctx.context_max) if ctx.context_max else None
    return {
        "hook_event_name": "Status",
        "model": {"id": ctx.model, "display_name": ctx.model},
        "workspace": {"current_dir": str(workspace_root), "project_dir": str(workspace_root)},
        "context_window": {
            "used_tokens": ctx.context_used,
            "context_window_size": ctx.context_max,
            "used_percentage": percent,
        },
        "cost": {"total_duration_ms": int(ctx.session_elapsed * 1000)},
        "raiker": {
            "state": ctx.state,
            "task": ctx.task,
            "pending_approvals": ctx.approvals,
            "git_branch": ctx.git_branch,
            "network": ctx.network,
        },
    }


def render_custom_status(ctx: StatusContext, workspace_root: str | Path) -> str | None:
    """The owner's command's output, or None to keep Raiker's own status line."""
    configured = configured_command(workspace_root)
    if configured is None:
        return None
    command, padding = configured
    # No shell: the command line is split into an argv, as this repo requires of
    # every process it starts. A script that needs pipes can be a script file.
    try:
        argv = shlex.split(command)
    except ValueError:
        return None
    if not argv:
        return None
    argv[0] = os.path.expanduser(argv[0])
    try:
        result = subprocess.run(  # noqa: S603 - the owner's own command, from a file only they can write
            argv,
            input=json.dumps(session_json(ctx, workspace_root)),
            capture_output=True,
            text=True,
            timeout=TIMEOUT_SECONDS,
            cwd=str(workspace_root),
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    lines = [line.rstrip() for line in result.stdout.splitlines() if line.strip()][:MAX_LINES]
    if not lines:
        return None
    pad = " " * padding
    return "\n".join(pad + line[:MAX_CHARS] for line in lines)
