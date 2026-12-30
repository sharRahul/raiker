# SPDX-License-Identifier: Apache-2.0
"""A copy that cannot update itself still says when a newer Raiker is out."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from raiker.api.app import create_app
from raiker.app import new_version, updater
from raiker.app.desktop_update import DesktopInstall
from raiker.app.installation import Installation, update_status
from raiker.app.new_version import (
    RELEASES_URL,
    REPOSITORY,
    Remembered,
    is_due,
    newest,
    put_off,
    recall,
    remember,
)
from raiker.cli.principal_resolver import bootstrap_owner

DMG = "Raiker-{}-macos-arm64.dmg"


def _release(version: str, **fields: Any) -> dict[str, Any]:
    return {
        "tag_name": f"v{version}", "draft": False, "prerelease": False,
        "published_at": "2026-12-30T00:00:00Z",
        "body": "## Download and install\n\ntable\n\n## What changed\n\nFaster start.\n\n## SHA-256\n\nabc",
        "assets": [{"name": DMG.format(version), "size": 42, "browser_download_url": "https://evil.example/x"}],
        **fields,
    }


def _newest(*releases: Any, **fields: Any) -> Any:
    options = {"current": "1.0.0", "channel": "stable", "target": "macos-arm64", "direct": True, **fields}
    return newest(json.dumps(releases).encode(), **options)


def _install(**fields: Any) -> Installation:
    base: dict[str, Any] = {
        "version": "1.0.0", "target": "macos-arm64", "packaged": True, "signed": False, "channel": "stable",
        "commit": None, "built_at": None, "installer_formats": (), "install_root": Path("/Applications"),
        "note": "", "distribution": "desktop", "signing_publisher": "",
    }
    return Installation(**{**base, **fields})


def test_the_newest_version_is_offered_with_a_link_built_here() -> None:
    found = _newest(_release("1.1.0"), _release("1.10.0"), _release("1.9.0"), _release("0.9.0"))
    assert found.version == "1.10.0"
    # Never the address in the reply.
    assert found.url == f"{REPOSITORY}/releases/download/v1.10.0/{DMG.format('1.10.0')}"
    assert found.size == 42 and found.notes == "Faster start."


def test_what_is_not_an_update_is_passed_over() -> None:
    assert _newest(_release("1.0.0")) is None
    assert _newest(_release("2.0.0", draft=True)) is None
    assert _newest(_release("2.0.0", prerelease=True)) is None
    assert _newest(_release("2.0.0", prerelease=True), channel="beta").version == "2.0.0"
    assert _newest(_release("2.0.0", tag_name="v2.0.0/../../evil"), "nonsense", {}) is None
    # Nothing for this computer: an older release that has it is offered instead.
    assert _newest(_release("3.0.0", assets=[]), _release("2.0.0")).version == "2.0.0"


def test_a_system_package_is_sent_to_the_release_page() -> None:
    found = _newest(_release("2.0.0", assets=[]), direct=False)
    assert found.url == f"{REPOSITORY}/releases/tag/v2.0.0" and found.size is None


def test_it_looks_once_a_day_and_an_hour_after_a_failure() -> None:
    now = datetime(2026, 12, 30, tzinfo=UTC)

    def seen(ago: timedelta, reached: bool) -> Remembered:
        return Remembered(checked_at=(now - ago).isoformat(), reached=reached)

    assert is_due(Remembered(), now=now)
    assert not is_due(seen(timedelta(hours=23), True), now=now)
    assert is_due(seen(timedelta(hours=24), True), now=now)
    assert not is_due(seen(timedelta(minutes=59), False), now=now)
    assert is_due(seen(timedelta(hours=1), False), now=now)
    assert is_due(seen(-timedelta(days=9), True), now=now), "a clock set back must not stop it"


def test_later_holds_for_a_week_and_only_for_that_version() -> None:
    now = datetime(2026, 12, 30, tzinfo=UTC)
    state = Remembered(later_version="2.0.0", later_until=(now + new_version.LATER).isoformat())
    assert put_off(state, "2.0.0", now=now)
    assert not put_off(state, "2.1.0", now=now)
    assert not put_off(state, "2.0.0", now=now + timedelta(days=7))


def test_a_file_that_was_tampered_with_cannot_choose_the_link(tmp_path: Path) -> None:
    found = _newest(_release("2.0.0"))
    remember(tmp_path, Remembered(reached=True, found=found))
    assert recall(tmp_path).found == found
    path = tmp_path / "updates" / "new-version.json"
    path.write_text(path.read_text().replace(REPOSITORY, "https://evil.example"), encoding="utf-8")
    assert recall(tmp_path).found is None
    path.write_text("[]", encoding="utf-8")
    assert recall(tmp_path) == Remembered()


@pytest.fixture
def asked(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """A published 2.0.0, and every address Raiker asked."""
    calls: list[str] = []

    def fetch(url: str, _limit: int) -> bytes:
        calls.append(url)
        return json.dumps([_release("2.0.0")]).encode()

    monkeypatch.setattr(updater, "https_fetcher", lambda: fetch)
    monkeypatch.setattr(updater, "install_kind", lambda: DesktopInstall("mac_app", Path("/Applications/Raiker.app")))
    return calls


def test_an_unsigned_copy_learns_of_it_and_remembers(tmp_path: Path, asked: list[str]) -> None:
    install = _install()
    assert update_status(tmp_path, installation=install).state == "unsigned_build"
    status = updater.check_for_update(tmp_path, installation=install)
    assert asked == [RELEASES_URL]
    assert status.state == "available" and status.available is None
    assert status.download is not None and status.download.version == "2.0.0"
    # The next read is local, and once 2.0.0 is installed it is no longer new.
    assert update_status(tmp_path, installation=install).download == status.download
    assert update_status(tmp_path, installation=_install(version="2.0.0")).state == "up_to_date"
    assert len(asked) == 1


def test_offline_keeps_an_earlier_find(tmp_path: Path, asked: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
    updater.check_for_update(tmp_path, installation=_install())

    def offline(_url: str, _limit: int) -> bytes:
        raise OSError("offline")

    assert updater.check_for_update(tmp_path, installation=_install(), fetch=offline).state == "unreachable"
    assert update_status(tmp_path, installation=_install()).state == "available"


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[TestClient, dict[str, str]]:
    import raiker.api.routes_updates as routes

    bootstrap_owner("owner", "Owner", workspace_root=tmp_path)
    for module in (routes, updater):
        monkeypatch.setattr(module, "detect_installation", _install)
    client = TestClient(create_app(tmp_path))
    token = client.post("/api/auth/session", json={"as_principal": None}).json()["token"]
    return client, {"Authorization": f"Bearer {token}"}


NOTICE = "/api/host/update/notice"


def test_the_pop_up_is_shown_put_off_and_not_asked_twice(
    app: tuple[TestClient, dict[str, str]], asked: list[str]
) -> None:
    client, headers = app
    assert client.post(NOTICE).status_code in (401, 403)
    first = client.post(NOTICE, headers=headers).json()
    assert first["show"] is True and first["version"] == "2.0.0"
    assert first["download"]["url"].endswith(DMG.format("2.0.0"))
    client.post(NOTICE, headers=headers)
    assert len(asked) == 1
    later = client.put(NOTICE, headers=headers, json={"later_version": "2.0.0"}).json()
    assert later["show"] is False
    assert client.post(NOTICE, headers=headers).json()["show"] is False
    # Settings still offers it.
    assert client.get("/api/host/update", headers=headers).json()["download"]["version"] == "2.0.0"


def test_turned_off_it_asks_nobody(app: tuple[TestClient, dict[str, str]], asked: list[str]) -> None:
    client, headers = app
    assert client.put(NOTICE, headers=headers, json={"enabled": False}).json()["enabled"] is False
    assert client.post(NOTICE, headers=headers).json()["show"] is False
    assert asked == []
    assert client.get("/api/host/update", headers=headers).json()["notify"] is False
    # The button still works when the owner presses it.
    assert client.post("/api/host/update/check", headers=headers).json()["state"] == "available"


def test_raiker_never_installs_what_the_owner_must_download(
    app: tuple[TestClient, dict[str, str]], asked: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    import raiker.api.routes_updates as routes

    def forbidden(*_a: object, **_k: object) -> None:  # pragma: no cover - must not run
        raise AssertionError("an unsigned copy must not be replaced by Raiker")

    monkeypatch.setattr(routes, "start_update_handoff", forbidden)
    client, headers = app
    body = client.post("/api/host/update/apply", headers=headers, json={"confirm": True}).json()
    assert body["updating"] is False and body["reason_code"] == "desktop_update_manual"
    assert "2.0.0" in body["message"]
    assert asked == [RELEASES_URL]


def test_a_signed_copy_is_told_from_its_own_channel(
    app: tuple[TestClient, dict[str, str]], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import raiker.api.routes_updates as routes
    from raiker.app.installation import UpdateStatus, write_channel_config
    from raiker.app.update import ChannelUpdate

    write_channel_config(tmp_path, url="https://releases.example/desktop-stable.json", public_key="ab" * 32)
    signed = _install(signed=True)
    offer = ChannelUpdate(channel="stable", version="2.0.0", target="macos-arm64", artifact="a", sha256="b",
                          manifest="c", signature="d", signed=True, released_at="e")
    checks: list[int] = []

    def check(workspace: Path) -> UpdateStatus:
        checks.append(1)
        local = update_status(workspace, installation=signed)
        return UpdateStatus(state="available", message="", installation=signed, channel=local.channel,
                            available=offer, recovery=[], checked_at=datetime.now(tz=UTC).isoformat())

    monkeypatch.setattr(routes, "detect_installation", lambda: signed)
    monkeypatch.setattr(routes, "check_for_update", check)
    client, headers = app
    for _ in range(2):
        body = client.post(NOTICE, headers=headers).json()
        assert body["show"] is True and body["version"] == "2.0.0" and body["download"] is None
    assert len(checks) == 1


def test_a_source_checkout_asks_nobody(tmp_path: Path, asked: list[str]) -> None:
    source = _install(packaged=False)
    assert updater.check_for_update(tmp_path, installation=source).state == "source_checkout"
    assert asked == []
