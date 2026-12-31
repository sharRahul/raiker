"""Telling the owner that a newer Raiker is out, for builds that cannot update themselves.

A build with no platform signature, or with no update channel, never replaces
itself (:mod:`raiker.app.updater`). It can still say that a newer version is
published, and open its download. Three rules keep that safe:

* **Only the list of releases is read**, from one fixed address, at most once a
  day while Raiker is open. It carries nothing about this computer or workspace.
* **Nothing in the answer becomes an address.** The reply says which versions
  and files exist; the links are built here from the version number.
* **Nothing is downloaded or installed by Raiker.** The owner's browser fetches
  the installer and the owner opens it.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from raiker.app.update import UpdateError, version_key

REPOSITORY = "https://github.com/sharRahul/Raiker"
RELEASES_URL = "https://api.github.com/repos/sharRahul/Raiker/releases?per_page=10"

CHECK_EVERY = timedelta(days=1)
#: After a failed check, so an hour offline does not cost a whole day.
RETRY_AFTER = timedelta(hours=1)
#: How long **Later** hides the pop-up for that version.
LATER = timedelta(days=7)
MAX_NOTES = 4000


@dataclass(frozen=True)
class NewVersion:
    version: str
    #: The installer for this computer, or the release page when there is none
    #: that suits how this copy was installed.
    url: str
    size: int | None
    notes: str | None
    released_at: str | None


def _notes(body: object) -> str | None:
    """The release's own *What changed* section, as plain text."""
    if not isinstance(body, str) or "## What changed" not in body:
        return None
    section = body.split("## What changed", 1)[1].split("\n## ", 1)[0].strip()
    return section[:MAX_NOTES] or None


def newest(
    payload: bytes, *, current: str, channel: str | None, target: str | None, direct: bool
) -> NewVersion | None:
    """The newest published version above ``current``, or ``None``.

    ``direct`` asks for the installer itself; a release with none for ``target``
    is passed over. A beta is offered only to a copy from the beta channel.
    """
    from raiker.app.desktop_release import release_asset_names

    listed = json.loads(payload)
    if not isinstance(listed, list):
        raise UpdateError("release_list_invalid")
    best: NewVersion | None = None
    for release in listed:
        if not isinstance(release, dict) or release.get("draft"):
            continue
        if release.get("prerelease") and channel != "beta":
            continue
        tag = str(release.get("tag_name", ""))
        version = tag.removeprefix("v")
        try:
            if version_key(version) <= version_key(best.version if best else current):
                continue
        except UpdateError:
            continue
        url, size = f"{REPOSITORY}/releases/tag/v{version}", None
        if direct:
            wanted = next(
                (name for name, (_, platform) in release_asset_names(version).items() if platform == target), ""
            )
            asset = next(
                (a for a in release.get("assets") or [] if isinstance(a, dict) and a.get("name") == wanted), None
            )
            if asset is None:
                continue
            url = f"{REPOSITORY}/releases/download/v{version}/{wanted}"
            size = asset.get("size") if isinstance(asset.get("size"), int) else None
        released = release.get("published_at")
        best = NewVersion(
            version=version, url=url, size=size, notes=_notes(release.get("body")),
            released_at=released if isinstance(released, str) else None,
        )
    return best


# ── what this workspace remembers ───────────────────────────────────────


@dataclass(frozen=True)
class Remembered:
    enabled: bool = True
    checked_at: str | None = None
    reached: bool = False
    found: NewVersion | None = None
    later_version: str | None = None
    later_until: str | None = None


def _path(workspace: str | Path) -> Path:
    return Path(workspace) / "updates" / "new-version.json"


def _when(text: str | None) -> datetime | None:
    try:
        moment = datetime.fromisoformat(text) if text else None
    except ValueError:
        return None
    return moment if moment is not None and moment.tzinfo is not None else None


def _found(value: Any) -> NewVersion | None:
    try:
        found = NewVersion(**value)
        version_key(found.version)
    except (TypeError, AttributeError, UpdateError):
        return None
    return found if found.url.startswith(f"{REPOSITORY}/releases/") else None


def recall(workspace: str | Path) -> Remembered:
    try:
        saved = json.loads(_path(workspace).read_text(encoding="utf-8"))
        return Remembered(**{**saved, "found": _found(saved.get("found"))})
    except (OSError, ValueError, TypeError, AttributeError):
        return Remembered()


def remember(workspace: str | Path, state: Remembered) -> None:
    path = _path(workspace)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(asdict(state), indent=2) + "\n", encoding="utf-8")


def is_due(state: Remembered, *, now: datetime | None = None) -> bool:
    last = _when(state.checked_at)
    moment = now or datetime.now(tz=UTC)
    # A clock set back must not stop the check for good.
    return last is None or last > moment or moment - last >= (CHECK_EVERY if state.reached else RETRY_AFTER)


def put_off(state: Remembered, version: str, *, now: datetime | None = None) -> bool:
    """Whether the owner chose **Later** for this version, and it still holds."""
    until = _when(state.later_until)
    return state.later_version == version and until is not None and (now or datetime.now(tz=UTC)) < until
