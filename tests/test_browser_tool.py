"""The built-in browser: reads freely under the web rules, acts only when approved."""

from __future__ import annotations

import http.server
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest

from raiker.models.tool_registry import TOOL_DEFINITIONS, ToolDefinition
from raiker.tools import browser

_PAGE = (
    b"<html><head><title>One</title><script>document.addEventListener('DOMContentLoaded',"
    b"()=>document.body.insertAdjacentHTML('beforeend','<p>made by script</p>'))</script></head>"
    b"<body><a href='/two'>next</a><input name=q>"
    b"<button onclick=\"document.title='clicked'\">Go</button>"
    b"<img src='http://169.254.169.254/latest/meta-data'></body></html>"
)


def _definition(name: str) -> ToolDefinition:
    return next(d for d in TOOL_DEFINITIONS if d.name == name)


def test_reading_is_ungated_and_acting_needs_approval() -> None:
    read, act = _definition("browser"), _definition("browser_act")
    assert read.read_shaped and not read.requires_approval
    assert act.requires_approval and not act.read_shaped
    assert read.capability == act.capability == "web_fetch"


def test_unknown_actions_are_refused_before_any_browser_starts() -> None:
    allow = lambda url: None  # noqa: E731
    assert browser.browse("s", {"action": "download"}, allow)["status"] == "failed"
    assert browser.act("s", {"action": "pay"}, allow)["status"] == "failed"


def test_the_owner_rules_refuse_this_machines_own_network(tmp_path: Path) -> None:
    from raiker.storage.sqlite import SQLiteStore

    check, _refusal = browser.web_url_check(tmp_path, SQLiteStore(tmp_path), None)
    assert check("http://127.0.0.1:8080/") is not None
    assert check("http://169.254.169.254/latest/meta-data") is not None
    assert check("file:///etc/passwd") is not None


@pytest.fixture
def site() -> Iterator[str]:
    if not browser.playwright_available():
        pytest.skip("Playwright is not installed")

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(_PAGE if self.path == "/" else b"<title>Two</title><p>page two</p>")

        def log_message(self, *args: object) -> None:
            return

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


def test_a_page_is_read_after_its_script_runs_and_private_requests_are_blocked(site: str) -> None:
    check = lambda url: None if url.startswith(site) else "private_address"  # noqa: E731
    try:
        opened = browser.browse("t1", {"action": "open", "url": site + "/"}, check)
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"no Chromium to launch: {exc}")
    if opened.get("error", {}).get("type") == "browser_error":
        pytest.skip("no Chromium to launch")
    assert "made by script" in opened["text"]
    assert any("169.254.169.254" in row for row in opened["blocked_requests"])

    links = browser.browse("t1", {"action": "links"}, check)["controls"]
    assert [c["tag"] for c in links] == ["a", "input", "button"]
    assert browser.browse("t1", {"action": "follow", "ref": "1"}, check)["title"] == "Two"
    assert browser.browse("t1", {"action": "back"}, check)["title"] == "One"
    assert browser.act("t1", {"action": "click", "ref": "3"}, check)["title"] == "clicked"

    shot = browser.browse("t1", {"action": "screenshot"}, check)
    taken = browser.manager().take_screenshot(shot["screenshot_id"])
    assert taken is not None
    media_type, data = taken
    assert media_type == "image/png" and data.startswith(b"\x89PNG")
    assert browser.manager().take_screenshot(shot["screenshot_id"]) is None
    browser.browse("t1", {"action": "close"}, check)
