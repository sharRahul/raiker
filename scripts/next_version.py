# SPDX-License-Identifier: Apache-2.0
"""Work out the next release's version from what has been released.

The first release is 0.1.0. After it:

* ``update`` raises the last number: 0.1.0, 0.1.1, 0.1.2 …
* ``major-change`` starts the next series: 0.1.x to 0.2.0, and from 1.0.0 on,
  1.x.y to 2.0.0.

A waiting draft is a refusal: it has no tag yet, so a second run would draft
the same version again. Publish or delete it first.

Usage (needs GH_TOKEN and GH_REPO): python scripts/next_version.py --change update
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from collections.abc import Iterable

CHANGES = ("update", "major-change")
FIRST = (0, 1, 0)
_TAG = re.compile(r"v(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)")


def next_version(released: Iterable[str], change: str) -> str:
    """The version after the newest of the *released* tags. Other tags are ignored."""
    if change not in CHANGES:
        raise ValueError(f"unknown change: {change}")
    versions = [tuple(map(int, match.groups())) for tag in released if (match := _TAG.fullmatch(tag))]
    if not versions:
        new = FIRST
    else:
        major, minor, patch = max(versions)
        if change == "update":
            new = (major, minor, patch + 1)
        else:
            new = (0, minor + 1, 0) if major == 0 else (major + 1, 0, 0)
    return ".".join(map(str, new))


def _github(path: str, jq: str) -> list[list[object]]:
    out = subprocess.run(
        ["gh", "api", "--paginate", f"repos/{os.environ['GH_REPO']}/{path}", "--jq", jq],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return [json.loads(line) for line in out.splitlines()]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--change", required=True, choices=CHANGES)
    args = parser.parse_args(argv)
    # Drafts are listed only to a token that may write releases.
    releases = _github("releases?per_page=100", ".[] | [.tag_name, .draft]")
    drafts = [str(tag) for tag, draft in releases if draft and _TAG.fullmatch(str(tag))]
    if drafts:
        sys.exit(f"refused: a draft is waiting ({', '.join(drafts)}). Publish or delete it, then start again.")
    tags = _github("git/matching-refs/tags/v", '.[] | [.ref | ltrimstr("refs/tags/")]')
    print(next_version([str(row[0]) for row in [*releases, *tags]], args.change))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
