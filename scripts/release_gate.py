# SPDX-License-Identifier: Apache-2.0
"""Refuse a release commit whose required verification did not pass.

The newest result per required check decides, so an old pass never outlives a
later failure. One kind of result is set aside: a job GitHub never gave a
runner. It ran nothing, so it says nothing about the commit, and the result
before it stands. If no result is left, the release is refused.

A result is set aside only on GitHub's own record: the job was cancelled, had
no runner, and carries the "not acquired by Runner" annotation. An aggregate
gate is set aside only when that is true of every job in its attempt that did
not succeed. Anything else, a manual cancellation included, blocks the release.

Usage (needs GH_TOKEN, GH_REPO and SHA): python scripts/release_gate.py
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Callable
from typing import Any

#: The two aggregate gates stand for every job of ci.yml and macos.yml (sandbox
#: proof legs included); a job added there is required without editing this.
AGGREGATE = frozenset({"All required checks pass (v2)", "macOS checks pass (v1)"})
REQUIRED = AGGREGATE | {
    "Data safety drills",
    "Engine tests (ubuntu-24.04)",
    "Engine tests (xcode-27)",
    "Engine tests (windows-latest)",
    "Live install and inference (ubuntu-24.04)",
    "Live install and inference (xcode-27)",
    "Live install and inference (windows-latest)",
}
NOT_ACQUIRED = "not acquired by Runner"

#: Reads `path` under the repository, returning one value per `jq` output line.
Api = Callable[[str, str], list[Any]]


def github(path: str, jq: str) -> list[Any]:
    out = subprocess.run(
        ["gh", "api", "--paginate", f"repos/{os.environ['GH_REPO']}/{path}", "--jq", jq],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return [json.loads(line) for line in out.splitlines()]


def _job_never_ran(api: Api, job_id: int, conclusion: str | None, runner: str | None) -> bool:
    if conclusion != "cancelled" or runner:
        return False
    messages = api(f"check-runs/{job_id}/annotations?per_page=100", ".[] | [.message]")
    return any(NOT_ACQUIRED in (message or "") for [message] in messages)


def never_ran(api: Api, name: str, job_id: int, conclusion: str | None) -> bool:
    """Whether this result exists only because GitHub had no runner to give."""
    if conclusion in (None, "success"):
        return False
    [[run_id, attempt, runner]] = api(
        f"actions/jobs/{job_id}", "[.run_id, .run_attempt, .runner_name]"
    )
    if name not in AGGREGATE:
        return _job_never_ran(api, job_id, conclusion, runner)
    others = [
        job
        for job in api(
            f"actions/runs/{run_id}/attempts/{attempt}/jobs?per_page=100",
            ".jobs[] | [.id, .conclusion, .runner_name]",
        )
        if job[0] != job_id and job[1] != "success"
    ]
    return bool(others) and all(_job_never_ran(api, *job) for job in others)


def problems(api: Api, sha: str) -> list[str]:
    """Why this commit may not be released; empty when it may."""
    # Only GitHub Actions' own check runs count: another app with checks:write
    # could post a run under the same name.
    results: dict[str, list[tuple[int, str | None]]] = {}
    for name, app, job_id, conclusion in api(
        f"commits/{sha}/check-runs?filter=all&per_page=100",
        ".check_runs[] | [.name, .app.slug, .id, .conclusion]",
    ):
        if app == "github-actions" and name in REQUIRED:
            results.setdefault(name, []).append((job_id, conclusion))

    # Say which are still running: a release started before CI ends (run
    # 43640908209) is refused the same way, but the remedy is to wait.
    running, failed, starved, absent = [], [], [], []
    for name in sorted(REQUIRED):
        if name not in results:
            absent.append(name)
            continue
        for job_id, conclusion in sorted(results[name], reverse=True):
            if never_ran(api, name, job_id, conclusion):
                print(f"set aside, GitHub had no runner: {name} (job {job_id})")
                continue
            if conclusion is None:
                running.append(name)
            elif conclusion != "success":
                failed.append(f"{name} ({conclusion})")
            break
        else:
            starved.append(name)
    return [
        f"{label}: {', '.join(names)}"
        for label, names in (
            ("still running (start the release again once they pass)", running),
            ("did not pass", failed),
            ("never got a runner (run the workflow again)", starved),
            ("never ran on this commit", absent),
        )
        if names
    ]


def main() -> None:
    found = problems(github, os.environ["SHA"])
    if found:
        sys.exit(
            "refused: required release verification has not passed on this commit; "
            + "; ".join(found)
        )
    print("all required release verification passed on this commit")


if __name__ == "__main__":
    main()
