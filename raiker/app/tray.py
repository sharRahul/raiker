from __future__ import annotations

import os
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import httpx


@dataclass(frozen=True)
class TrayMenuState:
    status_label: str
    pause_label: str
    restart_enabled: bool


def menu_state(host: dict[str, Any]) -> TrayMenuState:
    state = str(host.get("state", "needs attention"))
    labels = {
        "running": "Running",
        "paused": "Paused",
        "needs attention": "Needs attention",
        "stopped": "Stopped",
    }
    return TrayMenuState(
        labels.get(state, "Needs attention"), "Resume" if state == "paused" else "Pause",
        host.get("restartable") is True,
    )


TRAY_ICON_SIZE = (64, 64)

#: How long the tray's host-control session lasts; the tray signs in again after it.
TRAY_SESSION_SECONDS = 3600


def tray_image(image_module: Any, draw_module: Any) -> Any:
    """The system-tray icon: the shipped icon, or a drawn stand-in.

    The mark in the menu bar is the mark the product ships, because it is the one
    place the app is visible while it is doing nothing. It loads
    ``raiker/assets/raiker-icon.png`` through :func:`raiker.assets.icon_path`,
    downsampled to tray size with alpha preserved so it stays legible on a dark
    menu bar. The drawn shape survives only as the fallback for a build whose
    icon is missing: a tray with a placeholder is still a working tray, and
    failing to start one would remove the owner's Pause and Quit.
    """
    from raiker.assets import icon_path

    source = icon_path()
    if source is not None:
        try:
            with image_module.open(source) as handle:
                return handle.convert("RGBA").resize(TRAY_ICON_SIZE, image_module.LANCZOS)
        except (OSError, ValueError):
            pass
    # Match the application tile even when the packaged image is unreadable.
    image = image_module.new("RGBA", TRAY_ICON_SIZE, (0, 0, 0, 0))
    draw = draw_module.Draw(image)
    draw.rounded_rectangle((0, 0, 63, 63), radius=14, fill="#061932")
    draw.polygon([(8, 9), (30, 21), (42, 36), (17, 25)], fill="#fff5e9")
    draw.polygon([(17, 25), (42, 36), (26, 37), (21, 34)], fill="#78c3e2")
    draw.polygon([(26, 37), (42, 36), (18, 50)], fill="#9bd8ef")
    draw.polygon([(8, 56), (13, 42), (27, 36), (18, 50)], fill="#fff5e9")
    draw.polygon([(36, 25), (44, 18), (50, 17), (58, 21), (49, 24), (42, 36)], fill="#fff5e9")
    draw.ellipse((48, 19, 50, 20), fill="#061932")
    return image


def start_native_tray(base_url: str, new_secret: Callable[[], str]) -> threading.Thread:
    """``new_secret`` arms and returns a one-time sign-in secret; only this process can."""
    thread = threading.Thread(
        target=_run_native_tray,
        args=(base_url.rstrip("/"), new_secret),
        name="raiker-native-tray",
        daemon=True,
    )
    thread.start()
    return thread


#: What a new graphical session changes about reaching its display.
_DISPLAY_VARIABLES = ("DISPLAY", "XAUTHORITY")
_DISPLAY_RETRY_SECONDS = 15.0


class _TraySession:
    """The tray's host-control session, renewed once it has expired.

    The host refuses to renew one the owner signed out (``exchange_tray_session``).
    """

    def __init__(self, base_url: str, new_secret: Callable[[], str]) -> None:
        self._base_url = base_url
        self._new_secret = new_secret
        self._token: str | None = None
        self._ends = 0.0

    def sign_in(self) -> bool:
        if self._token is None or time.time() >= self._ends:
            self._token = _exchange(self._base_url, self._new_secret())
            self._ends = time.time() + TRAY_SESSION_SECONDS - 60
        return self._token is not None

    def request(self, method: str, path: str, body: dict[str, object] | None = None) -> httpx.Response | None:
        if not self.sign_in():
            return None
        try:
            return httpx.request(
                method, f"{self._base_url}{path}", json=body, timeout=3,
                headers={"Authorization": f"Bearer {self._token}"},
            )
        except httpx.HTTPError:
            return None


def _run_native_tray(base_url: str, new_secret: Callable[[], str]) -> None:
    """Show the tray, again after each sign-in when a service manager keeps the host up.

    Under ``systemd --user`` with lingering the host outlives the desktop. Its
    X11 connection does not, so the icon is started afresh when a display is
    back. Any other host shows it once.
    """
    session = _TraySession(base_url, new_secret)
    announced = False
    while True:
        try:
            pystray, image_module, draw_module = _tray_modules()
        except Exception as error:  # noqa: BLE001 - see below
            # Not only ImportError: on a machine with no display pystray's X11
            # backend raises `Xlib.error.DisplayNameError` while importing, and a
            # daemon thread that dies with a traceback reads as a crashed host. A
            # host without a tray is still a working host; say so once.
            if not announced:
                print(f"[raiker] No system tray here ({type(error).__name__}); use the Host control instead.")
                announced = True
            x11 = type(error).__module__.startswith("Xlib")
        else:
            if not session.sign_in():
                return
            announced = False
            x11 = str(pystray.Icon.__module__) == "pystray._xorg"
            _show_icon(pystray, image_module, draw_module, base_url, session)
        if not x11 or not _outlives_the_desktop():
            return
        _wait_for_display()


def _tray_modules() -> tuple[Any, Any, Any]:
    """The tray library, imported afresh: its X11 backend opens the display on import."""
    for name in [name for name in sys.modules if name.partition(".")[0] == "pystray"]:
        del sys.modules[name]
    import pystray  # type: ignore[import-untyped]
    from PIL import Image, ImageDraw

    return pystray, Image, ImageDraw


def _outlives_the_desktop() -> bool:
    from raiker.app.service import systemd_runs

    return sys.platform.startswith("linux") and systemd_runs(os.getpid())


def _wait_for_display() -> None:
    """Return once the user's service manager names a display, and use it.

    The desktop hands its session's variables to ``systemd --user`` at sign-in;
    this process still holds the ones it was started with.
    """
    from raiker.app.service import user_environment

    while True:
        threading.Event().wait(_DISPLAY_RETRY_SECONDS)
        found = user_environment()
        if not found.get("DISPLAY"):
            continue
        os.environ.update({name: found[name] for name in _DISPLAY_VARIABLES if found.get(name)})
        return


def _show_icon(pystray: Any, image_module: Any, draw_module: Any, base_url: str, session: _TraySession) -> None:
    """Run one icon until its display goes away."""

    def host() -> dict[str, Any]:
        response = session.request("GET", "/api/host")
        return response.json() if response is not None and response.is_success else {"state": "needs attention"}

    def post(path: str, body: dict[str, object] | None = None) -> None:
        session.request("POST", path, body or {})

    image = tray_image(image_module, draw_module)

    def items() -> tuple[Any, ...]:
        state = menu_state(host())
        return (
            pystray.MenuItem(state.status_label, None, enabled=False),
            pystray.MenuItem("Open Raiker", lambda: open_window(base_url)),
            pystray.MenuItem(
                state.pause_label,
                lambda: post("/api/host/resume" if state.pause_label == "Resume" else "/api/host/pause"),
            ),
            pystray.MenuItem(
                "Restart", lambda: post("/api/host/restart", {"confirm": True}),
                enabled=state.restart_enabled,
            ),
            pystray.MenuItem("Quit", lambda: post("/api/host/quit", {"confirm": True})),
        )

    try:
        icon = pystray.Icon("raiker", image, "Raiker", pystray.Menu(items))
        icon.run()
    except Exception as error:  # noqa: BLE001 - a tray backend failure must not read as a host crash
        print(f"[raiker] The system tray stopped ({type(error).__name__}); use the Host control instead.")


def open_window(base_url: str) -> None:
    """The tray's Open Raiker: the desktop window, or the browser without one."""
    from raiker.app.launcher import open_raiker

    open_raiker(f"{base_url}/")


def _exchange(base_url: str, secret: str) -> str | None:
    # On a fresh workspace the host answers 409 until the owner completes the
    # setup wizard. This daemon thread lives only as long as the host, so keep
    # waiting instead of silently removing the tray five seconds into first run.
    # BUG-362 — the secret is one-time: a request the client abandons after the
    # host consumed it can never succeed again. Give a host busy with first run
    # time to answer, and treat 401 as final rather than polling it forever.
    while True:
        try:
            response = httpx.post(
                f"{base_url}/api/tray/session", json={"secret": secret}, timeout=15
            )
            if response.is_success:
                token = response.json().get("token")
                return str(token) if token else None
            if response.status_code == 401:
                print("[raiker] The system tray could not sign in; use the Host control instead.")
                return None
        except httpx.HTTPError:
            pass
        threading.Event().wait(0.5)
