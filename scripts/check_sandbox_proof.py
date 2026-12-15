# SPDX-License-Identifier: Apache-2.0
"""Fail unless the native sandbox proof ran every case on the expected boundary.

`cargo test --test sandbox_proof` passes when the proof is switched off, so its
exit code alone proves nothing. This reads the per-case reports the suite
writes and fails on a missing report, a missing required case, a case
that ran on another boundary, or a case that did not pass.

Usage: python scripts/check_sandbox_proof.py --leg bubblewrap --report DIR
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

COMMON = (
    "workspace_write",
    "outside_write",
    "session_isolation",
    "process_cleanup",
    "network_denied",
    "network_filtered",
)

#: Each CI leg's required cases, and the boundary each case must have used.
REQUIRED: dict[str, dict[str, str]] = {
    "bubblewrap": {
        **{case: "bubblewrap" for case in COMMON},
        "temp_isolation": "bubblewrap",
        "approval_route": "bubblewrap",
    },
    "macos_account": {**{case: "macos_account" for case in COMMON}, "approval_route": "macos_account"},
    # Windows: the cases run in the AppContainer the runner uses for a plain
    # workspace; the restricted account must refuse, at the runner and through
    # the approval route, until its isolation gaps close.
    "appcontainer": {
        **{case: "appcontainer" for case in COMMON},
        "account_refused": "windows_account",
        "approval_route": "restricted_account",
    },
}


def problems(leg: str, report: Path) -> list[str]:
    if leg not in REQUIRED:
        return [f"unknown leg {leg!r}"]
    if not report.is_dir():
        return [f"no proof report at {report}"]
    found: list[str] = []
    for case, boundary in REQUIRED[leg].items():
        path = report / f"{case}.json"
        if not path.is_file():
            found.append(f"{case}: missing (the case did not run or was skipped)")
            continue
        try:
            entry = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            found.append(f"{case}: unreadable report")
            continue
        if not isinstance(entry, dict) or entry.get("case") != case:
            found.append(f"{case}: invalid case report")
            continue
        if entry.get("leg") != leg:
            found.append(f"{case}: reported for leg {entry.get('leg')!r}, not {leg}")
        if entry.get("selected") != boundary:
            found.append(f"{case}: ran on {entry.get('selected')!r}, expected {boundary}")
        # The native cases must measure the runner the package installs, not
        # the debug build beside the tests.
        if case != "approval_route" and entry.get("runner") != "installed":
            found.append(f"{case}: ran against the {entry.get('runner')!r} runner, not the installed one")
        if entry.get("result") != "pass":
            found.append(f"{case}: {entry.get('result')!r} — {entry.get('detail', '')}")
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--leg", required=True)
    parser.add_argument("--report", required=True, type=Path)
    args = parser.parse_args(argv)
    found = problems(args.leg, args.report)
    for line in found:
        print(f"sandbox proof: {line}", file=sys.stderr)
    if not found:
        print(f"sandbox proof: {len(REQUIRED[args.leg])} cases passed on {args.leg}")
    return 1 if found else 0


if __name__ == "__main__":
    raise SystemExit(main())
