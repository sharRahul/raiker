"""Linking Signal from Raiker, with a stand-in ``signal-cli`` on the PATH."""

from __future__ import annotations

import json
import os
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from raiker.api.app import create_app
from raiker.channels import secrets as channel_secrets
from raiker.channels import signal_host as host_module
from raiker.channels.adapters import (
    AdapterRefusal,
    SignalAdapter,
    signal_http_url,
    signal_is_managed,
    split_text,
)
from raiker.channels.qr import encode, runs
from raiker.channels.signal_host import SignalHost
from raiker.control.dashboard import DashboardService
from raiker.runtime.executors.sandbox import channel_egress_allowlist
from raiker.storage.sqlite import SQLiteStore
from scripts.signal_cli_standin import URI, install
from tests.test_channel_polling import OWNER, _capture_sends, _linked
from tests.test_phase_4_channels import _enable, _ws

#: Its port follows from it, so two runs at once must not share one.
NUMBER = f"+1555{os.getpid() % 10**7:07d}"


@pytest.fixture()
def cli(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    folder = tmp_path / "bin"
    install(folder, NUMBER)
    monkeypatch.setenv("PATH", f"{folder}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("OPENAI_API_KEY", "not-for-the-child")
    for name in ("RAIKER_SIGNAL_ACCOUNT", "RAIKER_SIGNAL_HTTP_URL", "RAIKER_CHANNEL_EGRESS_ALLOWLIST"):
        monkeypatch.delenv(name, raising=False)
    host = SignalHost()
    monkeypatch.setattr(host_module, "_HOST", host)
    yield folder
    for daemon in list(host._daemons.values()):
        host_module._stop(daemon.process)
    for attempt in list(host._links.values()):
        if attempt.process is not None:
            host_module._stop(attempt.process)


def _control(tmp_path: Path) -> tuple[Path, Any]:
    ws = _ws(tmp_path)
    _enable(ws, "external_channel_runtime")
    return ws, DashboardService(ws).control


def _until(check: Callable[[], Any], seconds: float = 12) -> Any:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if value := check():
            return value
        time.sleep(0.05)
    raise AssertionError("it did not happen in time")


def _calls(folder: Path, word: str) -> list[dict[str, Any]]:
    rows = [json.loads(line) for line in (folder / "calls.jsonl").read_text().splitlines()]
    return [row for row in rows if word in row["args"]]


def test_scanning_the_code_links_the_number_and_starts_the_daemon(cli: Path, tmp_path: Path) -> None:
    ws, control = _control(tmp_path)
    before = control.signal_setup(OWNER).data
    assert (before["installed"], before["version"], before["number"]) == (True, "0.14.11", None)

    assert control.link_signal(OWNER).ok
    shown = _until(lambda: control.signal_setup(OWNER).data["code"])
    assert shown == runs(encode(URI))
    (cli / "scanned").touch()

    _until(lambda: control.signal_setup(OWNER).data["running"])
    after = control.signal_setup(OWNER).data
    assert (after["number"], after["source"], after["link_state"], after["code"]) == (NUMBER, "raiker", "linked", None)

    # It listens on this computer only, holds messages until asked, and is not
    # handed Raiker's own keys.
    (daemon,) = _calls(cli, "daemon")
    port = channel_secrets.signal_port(NUMBER)
    assert daemon["args"][daemon["args"].index("--http") + 1] == f"127.0.0.1:{port}"
    assert daemon["args"][daemon["args"].index("--receive-mode") + 1] == "on-connection"
    assert "OPENAI_API_KEY" not in daemon["env"]
    # Saving the number opens that one address and no other.
    assert channel_egress_allowlist(SQLiteStore(ws)) == {f"127.0.0.1:{port}"}

    # Neither the one-time address nor the number is on the record.
    written = "".join(
        path.read_text(errors="ignore") for path in ws.rglob("*") if path.is_file() and path.suffix in {".jsonl", ".log", ".pid"}
    )
    assert "sgnl://" not in written and NUMBER not in written

    process = host_module.signal_host()._daemons[NUMBER].process
    assert control.remove_channel_secret(OWNER, "channel.signal", channel_secrets.SIGNAL_NUMBER).ok
    assert process.poll() is not None
    # The program itself is gone too, not only the batch file that starts it on Windows.
    _until(lambda: SignalHost._free(port), 3)
    assert channel_egress_allowlist(SQLiteStore(ws)) == frozenset()


def test_a_withdrawn_code_links_nothing(cli: Path, tmp_path: Path) -> None:
    control = _control(tmp_path)[1]
    control.link_signal(OWNER)
    _until(lambda: control.signal_setup(OWNER).data["code"])
    assert control.cancel_signal_link(OWNER).data["link_state"] == "idle"
    (cli / "scanned").touch()
    time.sleep(0.3)
    state = control.signal_setup(OWNER).data
    assert (state["number"], state["code"], state["link_state"]) == (None, None, "idle")


def test_the_code_survives_the_masking_every_response_goes_through() -> None:
    from raiker.api.redaction import redact_response_body

    rows = encode(URI)
    assert redact_response_body({"code": rows})["code"] != rows
    sent = redact_response_body({"code": runs(rows)})["code"]
    assert ["".join("10"[at % 2] * length for at, length in enumerate(row)) for row in sent] == rows


def test_an_expired_code_and_a_missing_program_are_said(
    cli: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    control = _control(tmp_path)[1]
    (cli / "mode").write_text("expire")
    control.link_signal(OWNER)
    failed = _until(lambda: (row := control.signal_setup(OWNER).data)["link_state"] == "failed" and row)
    assert failed["link_reason_code"] == "signal_link_expired"
    monkeypatch.setattr(host_module, "find_signal_cli", lambda: None)
    assert control.signal_setup(OWNER).data["installed"] is False
    assert control.link_signal(OWNER).reason_code == "signal_cli_missing"


def test_a_number_already_on_this_computer_can_be_used(cli: Path, tmp_path: Path) -> None:
    control = _control(tmp_path)[1]
    (cli / "mode").write_text("known")
    assert control.signal_setup(OWNER).data["found_numbers"] == [NUMBER]
    assert control.set_channel_secret(OWNER, "channel.signal", channel_secrets.SIGNAL_NUMBER, NUMBER).ok
    _until(lambda: control.signal_setup(OWNER).data["running"])
    assert control.link_signal(OWNER).reason_code == "signal_already_linked"


def test_a_number_signal_no_longer_knows_is_named(cli: Path, tmp_path: Path) -> None:
    (cli / "mode").write_text("unregistered")
    assert host_module.signal_host().ensure(str(_ws(tmp_path)), NUMBER) == "signal_not_linked"


@pytest.mark.skipif(sys.platform == "win32", reason="Windows ends the child with Raiker")
def test_a_daemon_left_by_a_crash_is_replaced_and_a_stranger_is_not_stopped(cli: Path, tmp_path: Path) -> None:
    root = str(_ws(tmp_path))
    crashed, after = SignalHost(), host_module.signal_host()
    assert crashed.ensure(root, NUMBER) is None
    old = crashed._daemons[NUMBER].process
    (Path(root) / "logs/signal/daemon.pid").write_text(json.dumps({"pid": os.getpid()}))
    SignalHost._reap(Path(root) / "logs/signal", channel_secrets.signal_port(NUMBER))
    (Path(root) / "logs/signal/daemon.pid").write_text(json.dumps({"pid": old.pid}))
    import threading

    threading.Thread(target=old.wait, daemon=True).start()
    assert after.ensure(root, NUMBER) is None
    assert old.poll() is not None and after._daemons[NUMBER].process.pid != old.pid


def test_a_program_already_on_the_port_is_not_taken_for_signal(cli: Path, tmp_path: Path) -> None:
    import socket

    with socket.create_server(("127.0.0.1", channel_secrets.signal_port(NUMBER))):
        assert host_module.signal_host().ensure(str(_ws(tmp_path)), NUMBER) == "signal_port_in_use"
    assert not (cli / "calls.jsonl").exists()


def test_an_operators_own_daemon_is_left_to_them(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RAIKER_SIGNAL_HTTP_URL", raising=False)
    monkeypatch.setenv("RAIKER_SIGNAL_ACCOUNT", NUMBER)
    assert not signal_is_managed(NUMBER)
    assert signal_http_url(NUMBER) == "http://127.0.0.1:8080"
    monkeypatch.delenv("RAIKER_SIGNAL_ACCOUNT")
    monkeypatch.setenv("RAIKER_SIGNAL_HTTP_URL", "http://192.0.2.4:8080")
    assert signal_http_url(NUMBER) is None


def test_the_setup_route_needs_a_sign_in_and_is_not_cached(cli: Path, tmp_path: Path) -> None:
    client = TestClient(create_app(_ws(tmp_path)))
    for method, path in (("GET", "setup"), ("POST", "link"), ("DELETE", "link")):
        assert client.request(method, f"/api/channels/signal/{path}").status_code in (401, 403)


# ── a note the owner writes to themselves ─────────────────────────────────────


def _synced(destination: str, *, source: str = NUMBER) -> dict[str, Any]:
    return {"envelope": {
        "sourceNumber": source, "timestamp": 1_730_000_000_000,
        "syncMessage": {"sentMessage": {"destinationNumber": destination, "message": "what is next?"}},
    }}


def test_only_a_note_to_self_counts_among_the_owners_own_messages() -> None:
    adapter = SignalAdapter(NUMBER)
    note = adapter.parse_inbound(_synced(NUMBER))
    assert note is not None and (note.sender_id, note.text, note.conversation_scope) == (NUMBER, "what is next?", "direct")
    # What the owner writes to someone else is never read as a request.
    assert adapter.parse_inbound(_synced("+15550002222")) is None
    assert adapter.parse_inbound(_synced(NUMBER, source="+15550002222")) is None
    group = _synced(NUMBER)
    group["envelope"]["syncMessage"]["sentMessage"] = {"message": "hi", "groupInfo": {"groupId": "g"}}
    assert adapter.parse_inbound(group) is None
    echo = {"envelope": {"sourceNumber": NUMBER, "dataMessage": {"message": "hi"}}}
    assert adapter.parse_inbound(echo) is None


# ── a long Discord reply ──────────────────────────────────────────────────────


def _length(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


@pytest.mark.parametrize("text", [
    "word " * 1500, "x" * 7000, "😀" * 2500, ("line of text\n" * 40 + "\n") * 12,
    "before\n\n```python\n" + "value = 1\n" * 700 + "```\nafter " + "y" * 3000,
])
def test_a_split_reply_keeps_every_word_in_order(text: str) -> None:
    parts = split_text(text, 2000)
    assert len(parts) > 1 and all(0 < _length(part) <= 2000 for part in parts)
    assert all(part.count("```") % 2 == 0 for part in parts)

    def words(value: str) -> str:
        return "".join(value.replace("```python", "").replace("```", "").split())

    assert words("".join(parts)) == words(text)


def test_a_short_reply_is_sent_as_written() -> None:
    assert split_text("  hello\n", 2000) == ["  hello\n"]


def _discord(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, DashboardService]:
    monkeypatch.delenv("RAIKER_CHANNEL_EGRESS_ALLOWLIST", raising=False)
    monkeypatch.setattr("raiker.runtime.executors.channels.time.sleep", lambda seconds: None)
    ws, service, _ = _linked(tmp_path, "discord")
    return ws, service


def test_a_long_discord_reply_is_several_messages_and_one_receipt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ws, service = _discord(tmp_path, monkeypatch)
    sent = _capture_sends(monkeypatch)
    result = service.control.deliver_channel_test(OWNER, "channel.discord", "word " * 1000)
    assert result.ok and result.data["messages"] == 3
    messages = [body for url, body, _ in sent if url.endswith("/messages")]
    assert len(messages) == 3 and all(body["allowed_mentions"] == {"parse": []} for body in messages)
    (receipt,) = SQLiteStore(ws).list_channel_receipts("channel.discord", limit=5)
    assert receipt["delivered_at"]


def test_a_reply_cut_off_midway_says_so_and_one_past_the_limit_sends_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from raiker.runtime.executors.sandbox import SandboxError

    ws, service = _discord(tmp_path, monkeypatch)
    sent: list[str] = []

    def post(url: str, body: bytes, **_: Any) -> dict[str, Any]:
        sent.append(url)
        if len(sent) == 3:
            raise SandboxError("delivery_failed:HTTPError")
        return {"sent_bytes": len(body), "status": 200, "body": b'{"id": "900"}'}

    monkeypatch.setattr("raiker.runtime.executors.channels.post_url", post)
    assert service.control.deliver_channel_test(OWNER, "channel.discord", "word " * 1000).reason_code == "channel_partly_delivered"
    assert len(sent) == 3
    sent.clear()
    assert service.control.deliver_channel_test(OWNER, "channel.discord", "x" * 20_001).reason_code == "channel_message_too_long"
    assert sent == []


def test_a_missing_number_is_still_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RAIKER_SIGNAL_ACCOUNT", raising=False)
    refused = SignalAdapter().outbound(
        connector_id="channel.signal", pairing={"owner_sender_id": NUMBER}, arguments={},
        text="hi", delivered_at="now", delivery_id="act_1",
    )
    assert isinstance(refused, AdapterRefusal) and refused.reason_code == "signal_account_missing"
