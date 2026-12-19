"""A built-in headless browser, for pages that build themselves with script.

Two tools, the way Claude's own browser splits them:

* ``browser`` reads: open a page, read its text, list its links and controls,
  follow a link, go back, scroll, take a screenshot. It answers to the
  ``web_fetch`` gate like every other web read, and needs no approval.
* ``browser_act`` acts on a site: click a control, type into a field, choose
  an option, press a key. Those can submit forms, send messages or buy things,
  so the owner approves each one.

Every request the page makes, not only the address the model opened (scripts,
frames, images, redirects, fetches), is judged by
:func:`raiker.runtime.web_access.check_web_read` against the owner's rules,
and refused when it would reach this machine's own network. Downloads and
service workers are off. What a page says is untrusted data, never instructions.

Playwright is an optional dependency (``pip install playwright``); when
it is missing the tools say so instead of failing.
"""

from __future__ import annotations

import contextlib
import os
import queue
import shutil
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

BROWSE_ACTIONS = ("open", "read", "links", "follow", "back", "scroll", "screenshot", "close")
ACT_ACTIONS = ("click", "type", "select", "press")

MAX_TEXT_CHARS = 20_000
MAX_LINKS = 60
MAX_CONTROLS = 60
NAV_TIMEOUT_MS = 20_000
IDLE_CLOSE_SECONDS = 15 * 60
_SCREENSHOT_KEEP = 8

#: Checks one URL a page wants to load. Returns None to allow it, or a reason.
UrlCheck = Callable[[str], str | None]

_CONTROLS_JS = """
(max) => {
  const out = [];
  const nodes = document.querySelectorAll(
    'a[href], button, input, textarea, select, [role=button], [role=link], [contenteditable=true]');
  for (const el of nodes) {
    if (out.length >= max) break;
    const r = el.getBoundingClientRect();
    if (r.width === 0 || r.height === 0) continue;
    const ref = String(out.length + 1);
    el.setAttribute('data-raiker-ref', ref);
    const tag = el.tagName.toLowerCase();
    const label = (el.getAttribute('aria-label') || el.innerText || el.value ||
                   el.getAttribute('placeholder') || el.getAttribute('name') || '').trim().slice(0, 80);
    out.push({ref, tag, type: el.getAttribute('type') || '', label,
              href: tag === 'a' ? el.href : ''});
  }
  return out;
}
"""


def _not_available(message: str) -> dict[str, Any]:
    return {"status": "failed", "error": {"type": "browser_unavailable", "message": message}}


def _failed(kind: str, message: str) -> dict[str, Any]:
    return {"status": "failed", "error": {"type": kind, "message": message}}


def playwright_available() -> bool:
    import importlib.util

    return importlib.util.find_spec("playwright") is not None


def _chromium_path() -> str | None:
    """A Chromium to launch when Playwright's own download is not installed."""
    configured = os.environ.get("RAIKER_BROWSER_EXECUTABLE", "").strip()
    if configured:
        return configured
    for candidate in ("/opt/pw-browsers/chromium", "chromium", "chromium-browser", "google-chrome"):
        found = candidate if Path(candidate).exists() else shutil.which(candidate)
        if found:
            return found
    return None


@dataclass
class _Tab:
    context: Any
    page: Any
    url_check: UrlCheck
    used_at: float = field(default_factory=time.monotonic)
    blocked: list[str] = field(default_factory=list)


class BrowserManager:
    """One headless Chromium, one tab per conversation, on a thread of its own.

    Playwright's sync API must stay on the thread that started it, and a broker
    call may come from any thread or from inside an event loop, so every call
    is handed to the worker thread and waited for.
    """

    def __init__(self) -> None:
        self._jobs: queue.Queue[tuple[Callable[[], Any], queue.Queue[tuple[bool, Any]]]] = (
            queue.Queue()
        )
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._playwright: Any = None
        self._browser: Any = None
        self._tabs: dict[str, _Tab] = {}
        self._screenshots: dict[str, tuple[str, bytes]] = {}

    # ── thread plumbing ──────────────────────────────────────────────────
    def _worker(self) -> None:
        while True:
            job, reply = self._jobs.get()
            try:
                reply.put((True, job()))
            except Exception as exc:  # noqa: BLE001 - handed back to the caller
                reply.put((False, exc))

    def _call(self, job: Callable[[], Any], timeout: float = 60.0) -> Any:
        with self._lock:
            if self._thread is None:
                self._thread = threading.Thread(
                    target=self._worker, name="raiker-browser", daemon=True
                )
                self._thread.start()
        reply: queue.Queue[tuple[bool, Any]] = queue.Queue()
        self._jobs.put((job, reply))
        ok, value = reply.get(timeout=timeout)
        if not ok:
            raise value
        return value

    # ── on the worker thread ─────────────────────────────────────────────
    def _ensure_browser(self) -> None:
        if self._browser is not None:
            return
        import importlib

        # Imported by name: Playwright is optional and ships no type stubs.
        sync_playwright = importlib.import_module("playwright.sync_api").sync_playwright

        self._playwright = sync_playwright().start()
        try:
            self._browser = self._playwright.chromium.launch(headless=True)
        except Exception:  # noqa: BLE001 - no bundled browser: try one on the machine
            path = _chromium_path()
            if path is None:
                raise
            self._browser = self._playwright.chromium.launch(
                headless=True, executable_path=path, args=["--no-sandbox"]
            )

    def _close_idle(self) -> None:
        now = time.monotonic()
        for key, tab in list(self._tabs.items()):
            if now - tab.used_at > IDLE_CLOSE_SECONDS:
                self._close_tab(key)

    def _close_tab(self, key: str) -> None:
        tab = self._tabs.pop(key, None)
        if tab is not None:
            with contextlib.suppress(Exception):  # already gone
                tab.context.close()

    def _tab(self, key: str, url_check: UrlCheck) -> _Tab:
        self._close_idle()
        tab = self._tabs.get(key)
        if tab is not None:
            tab.url_check = url_check
            tab.used_at = time.monotonic()
            return tab
        self._ensure_browser()
        context = self._browser.new_context(
            accept_downloads=False,
            service_workers="block",
            java_script_enabled=True,
            viewport={"width": 1280, "height": 900},
        )
        tab = _Tab(context=context, page=None, url_check=url_check)

        def guard(route: Any) -> None:
            url = route.request.url
            if url.startswith(("data:", "blob:", "about:")):
                route.continue_()
                return
            reason = tab.url_check(url)
            if reason is None:
                route.continue_()
                return
            if len(tab.blocked) < 20:
                tab.blocked.append(f"{url[:200]} ({reason})")
            route.abort("blockedbyclient")

        context.route("**/*", guard)
        tab.page = context.new_page()
        tab.page.set_default_timeout(NAV_TIMEOUT_MS)
        self._tabs[key] = tab
        return tab

    # ── public ───────────────────────────────────────────────────────────
    def run(
        self, key: str, url_check: UrlCheck, fn: Callable[[_Tab], dict[str, Any]]
    ) -> dict[str, Any]:
        def job() -> dict[str, Any]:
            tab = self._tab(key, url_check)
            tab.blocked.clear()
            result = fn(tab)
            if tab.blocked:
                result["blocked_requests"] = list(tab.blocked)
            return result

        return dict(self._call(job))

    def close(self, key: str) -> None:
        if self._thread is not None:
            self._call(lambda: self._close_tab(key))

    def keep_screenshot(self, data: bytes) -> str:
        shot_id = f"shot_{uuid.uuid4().hex[:16]}"
        self._screenshots[shot_id] = ("image/png", data)
        while len(self._screenshots) > _SCREENSHOT_KEEP:
            self._screenshots.pop(next(iter(self._screenshots)))
        return shot_id

    def take_screenshot(self, shot_id: str) -> tuple[str, bytes] | None:
        """The screenshot's bytes, once: it leaves memory when it is read."""
        return self._screenshots.pop(shot_id, None)


_MANAGER = BrowserManager()


def manager() -> BrowserManager:
    return _MANAGER


# ── page helpers (worker thread) ─────────────────────────────────────────
def _page_summary(tab: _Tab, *, with_text: bool) -> dict[str, Any]:
    from raiker.runtime.web_access import html_to_text

    page = tab.page
    result: dict[str, Any] = {
        "status": "success",
        "url": page.url,
        "title": page.title(),
        "untrusted": True,
    }
    if with_text:
        _title, text = html_to_text(page.content())
        result["text"] = text[:MAX_TEXT_CHARS]
        result["text_truncated"] = len(text) > MAX_TEXT_CHARS
    return result


def _controls(tab: _Tab) -> list[dict[str, str]]:
    return list(tab.page.evaluate(_CONTROLS_JS, MAX_CONTROLS))


def _goto(tab: _Tab, url: str) -> str | None:
    reason = tab.url_check(url)
    if reason is not None:
        return reason
    tab.page.goto(url, wait_until="domcontentloaded")
    with contextlib.suppress(Exception):  # a page that keeps polling is still readable
        tab.page.wait_for_load_state("networkidle", timeout=5_000)
    return None


def browse(key: str, arguments: dict[str, Any], url_check: UrlCheck) -> dict[str, Any]:
    """Run one ``browser`` (read) action for conversation *key*."""
    if not playwright_available():
        return _not_available("The browser needs Playwright: pip install playwright.")
    action = str(arguments.get("action") or "").strip()
    if action not in BROWSE_ACTIONS:
        return _failed("invalid_action", f"action must be one of {list(BROWSE_ACTIONS)}.")
    if action == "close":
        manager().close(key)
        return {"status": "success", "closed": True}

    def fn(tab: _Tab) -> dict[str, Any]:
        if action == "open":
            url = str(arguments.get("url") or "").strip()
            if not url:
                return _failed("missing_argument", "open needs url.")
            reason = _goto(tab, url)
            if reason is not None:
                return _failed("web_url_refused", f"That address cannot be opened ({reason}).")
            return _page_summary(tab, with_text=True)
        if tab.page.url in ("", "about:blank"):
            return _failed("no_page", "Open a page first with action=open.")
        if action == "read":
            return _page_summary(tab, with_text=True)
        if action == "links":
            result = _page_summary(tab, with_text=False)
            result["controls"] = _controls(tab)
            return result
        if action == "follow":
            ref = str(arguments.get("ref") or "").strip()
            match = next((c for c in _controls(tab) if c["ref"] == ref and c["href"]), None)
            if match is None:
                return _failed("unknown_ref", "ref must be a link's ref from action=links.")
            reason = _goto(tab, match["href"])
            if reason is not None:
                return _failed("web_url_refused", f"That link cannot be opened ({reason}).")
            return _page_summary(tab, with_text=True)
        if action == "back":
            tab.page.go_back(wait_until="domcontentloaded")
            return _page_summary(tab, with_text=True)
        if action == "scroll":
            down = str(arguments.get("direction") or "down") != "up"
            tab.page.mouse.wheel(0, 800 if down else -800)
            tab.page.wait_for_timeout(300)
            return _page_summary(tab, with_text=False)
        # screenshot
        data = tab.page.screenshot(type="png", full_page=False)
        shot_id = manager().keep_screenshot(data)
        result = _page_summary(tab, with_text=False)
        result.update(
            {
                "screenshot_id": shot_id,
                "image": {"media_type": "image/png", "bytes": len(data)},
                "text": "Screenshot of the page. It is attached for you to view.",
            }
        )
        return result

    try:
        return manager().run(key, url_check, fn)
    except Exception as exc:  # noqa: BLE001 - reported, never raised into the turn
        return _failed("browser_error", f"The browser could not do that: {type(exc).__name__}.")


def act(key: str, arguments: dict[str, Any], url_check: UrlCheck) -> dict[str, Any]:
    """Run one approved ``browser_act`` action for conversation *key*."""
    if not playwright_available():
        return _not_available("The browser needs Playwright: pip install playwright.")
    action = str(arguments.get("action") or "").strip()
    if action not in ACT_ACTIONS:
        return _failed("invalid_action", f"action must be one of {list(ACT_ACTIONS)}.")
    ref = str(arguments.get("ref") or "").strip()
    if action != "press" and not ref.isdigit():
        return _failed(
            "missing_argument", f"{action} needs ref, a control's ref from browser action=links."
        )

    def fn(tab: _Tab) -> dict[str, Any]:
        if tab.page.url in ("", "about:blank"):
            return _failed("no_page", "Open a page first with browser action=open.")
        # Refs are re-numbered on each listing; number them again so the ref
        # the model saw still names the same control on an unchanged page.
        _controls(tab)
        target = tab.page.locator(f'[data-raiker-ref="{ref}"]') if ref else None
        if target is not None and target.count() == 0:
            return _failed(
                "unknown_ref", "No control has that ref now; list them again with action=links."
            )
        if action == "click" and target is not None:
            target.first.click()
        elif action == "type" and target is not None:
            target.first.fill(str(arguments.get("text") or ""))
            if arguments.get("submit"):
                target.first.press("Enter")
        elif action == "select" and target is not None:
            target.first.select_option(str(arguments.get("value") or ""))
        else:
            key_name = str(arguments.get("key") or "").strip()
            if not key_name:
                return _failed("missing_argument", "press needs key, such as Enter or Tab.")
            (target.first if target is not None else tab.page.keyboard).press(key_name)
        with contextlib.suppress(Exception):  # no navigation followed
            tab.page.wait_for_load_state("domcontentloaded", timeout=10_000)
        result = _page_summary(tab, with_text=True)
        result["action"] = action
        return result

    try:
        return manager().run(key, url_check, fn)
    except Exception as exc:  # noqa: BLE001 - reported, never raised into the turn
        return _failed("browser_error", f"The browser could not do that: {type(exc).__name__}.")


def web_url_check(
    workspace_root: str | Path, store: Any, principal_id: str | None
) -> tuple[UrlCheck, dict[str, Any] | None]:
    """The owner's web rules as a URL check, and the gate refusal if web access is off."""
    from raiker.runtime.web_access import WebAccessService, check_web_read

    service = WebAccessService(workspace_root, store, principal_id=principal_id)
    refusal = service.governance_refusal("Browser")
    rules = service.blocklist()

    def check(url: str) -> str | None:
        decision, _url, _alerts = check_web_read(url, rules)
        return None if decision.allowed else str(getattr(decision, "reason", "") or "refused")

    return check, refusal
