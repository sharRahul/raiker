from __future__ import annotations

import os
from types import SimpleNamespace

import pytest

from raiker.app import service, tray
from raiker.app.tray import menu_state


def test_tray_menu_uses_host_state_as_its_single_source_of_truth() -> None:
    running = menu_state({"state": "running", "waiting": []})
    assert running.status_label == "Running"
    assert running.pause_label == "Pause"

    paused = menu_state({"state": "paused", "waiting": []})
    assert paused.status_label == "Paused"
    assert paused.pause_label == "Resume"

    attention = menu_state({"state": "needs attention", "waiting": [{"kind": "blocked_task"}]})
    assert attention.status_label == "Needs attention"


def test_tray_restart_is_available_only_when_the_host_can_restart() -> None:
    assert not menu_state({"state": "running", "restartable": False}).restart_enabled
    assert not menu_state({"state": "running"}).restart_enabled
    assert menu_state({"state": "running", "restartable": True}).restart_enabled


@pytest.mark.parametrize(("supervised", "shown"), [(True, 2), (False, 1)])
def test_the_icon_returns_after_a_sign_out_only_under_the_service_manager(
    monkeypatch: pytest.MonkeyPatch, supervised: bool, shown: int
) -> None:
    class Icon:
        pass

    Icon.__module__ = "pystray._xorg"
    icons: list[str] = []
    monkeypatch.setattr(tray, "_tray_modules", lambda: (SimpleNamespace(Icon=Icon), None, None))
    monkeypatch.setattr(tray._TraySession, "sign_in", lambda self: len(icons) < 2)
    monkeypatch.setattr(tray, "_show_icon", lambda *_args: icons.append(os.environ["DISPLAY"]))
    monkeypatch.setattr(tray, "_outlives_the_desktop", lambda: supervised)
    monkeypatch.setattr(tray.threading.Event, "wait", lambda self, timeout: True)
    monkeypatch.setattr(
        service.subprocess, "run",
        lambda *_args, **_kwargs: SimpleNamespace(returncode=0, stdout="LANG=C\nDISPLAY=:7\n"),
    )
    monkeypatch.setenv("DISPLAY", ":0")
    tray._run_native_tray("http://127.0.0.1:1", lambda: "secret")
    assert icons == [":0", ":7"][:shown]
