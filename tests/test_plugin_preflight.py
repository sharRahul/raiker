"""#3 — a plugin's preflight is read-only: opening its details starts nothing."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import pytest

from raiker.contracts.models import PluginInstallRecord
from raiker.control.dashboard import DashboardService
from raiker.storage.sqlite import SQLiteStore


def _install(store: SQLiteStore, *, status: str = "installed") -> None:
    store.insert_plugin_install_record(
        PluginInstallRecord(
            record_id="pir_1", plugin_id="acme.notes", version="2.1.0",
            trust_level="untrusted", checksum="sha256:abc", signature=None,
            source_url="https://example.com/acme", commit_sha="deadbeef",
            permissions_json='["tool:read_file", "network:fetch", "subprocess:sh", "custom:x"]',
            status=status, installed_at="2026-12-01T00:00:00Z", installed_by="owner",
        )
    )


@pytest.fixture()
def service(tmp_path: Path) -> DashboardService:
    store = SQLiteStore(tmp_path)
    store.bootstrap()
    _install(store)
    return DashboardService(tmp_path)


def test_preflight_separates_declared_verified_granted_and_active(service: DashboardService) -> None:
    view = service.plugin_preflight("acme.notes")
    assert view is not None
    policies = {p["permission"]: p["policy"] for p in view["permissions"]}
    assert policies == {
        "tool:read_file": "read_only",
        "network:fetch": "needs_approval",
        "subprocess:sh": "denied",
        "custom:x": "unknown",
    }
    assert view["declared"]["advisory"] is True
    assert view["declared"]["commit_sha"] == "deadbeef"
    assert view["verified"]["denied_permissions"] == ["subprocess:sh"]
    assert view["verified"]["signature_level"] == "unsigned"
    assert "subprocess:sh" not in view["granted"]["permissions"]
    assert view["runtime_started"] is False


def test_a_revoked_plugin_is_granted_and_active_nothing(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path)
    store.bootstrap()
    _install(store, status="revoked")
    view = DashboardService(tmp_path).plugin_preflight("acme.notes")
    assert view is not None
    assert view["granted"]["permissions"] == []
    assert view["active"]["hooks"] == 0 and view["active"]["mcp_servers"] == []


def test_an_unknown_plugin_has_no_preflight(service: DashboardService) -> None:
    assert service.plugin_preflight("nope") is None


def test_opening_preflight_never_starts_a_runtime(
    service: DashboardService, monkeypatch: pytest.MonkeyPatch
) -> None:
    started: list[str] = []

    def _refuse(*args: Any, **kwargs: Any) -> Any:
        started.append(repr(args[:1]))
        raise AssertionError("preflight started a process")

    monkeypatch.setattr(subprocess, "Popen", _refuse)
    monkeypatch.setattr(subprocess, "run", _refuse)
    import asyncio

    monkeypatch.setattr(asyncio, "create_subprocess_exec", _refuse)
    monkeypatch.setattr(asyncio, "create_subprocess_shell", _refuse)
    from raiker.runtime.executors import tier4_plugins

    for name in dir(tier4_plugins):
        obj = getattr(tier4_plugins, name)
        if isinstance(obj, type) and hasattr(obj, "execute"):
            monkeypatch.setattr(obj, "execute", _refuse)
    assert service.plugin_preflight("acme.notes") is not None
    assert started == []
