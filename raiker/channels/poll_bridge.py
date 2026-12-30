"""Telegram, Discord and Slack inbound: the host asks for messages, nobody calls it.

A webhook needs a public HTTPS address, which a desktop has not got. Each of
these platforms can instead be *asked* by the bot whether anything has arrived,
so a channel works from a laptop behind a router with nothing exposed (ADR-0007).

Like :mod:`raiker.channels.signal_bridge`, this module is only a pump. It turns
what the platform returns into an :class:`InboundMessage` with that channel's
adapter and hands it to the ``_handle_inbound`` path every channel takes:
pairing, the sender allowlist, the budgets, duplicate suppression, the loop
guard, redaction, the audit event and the owner's stored route all apply there.
Nothing here decides whether a message is allowed.

It asks only while all of these hold, and re-reads them before every request:
the pairing is on, the ``external_channel_runtime`` capability is on, a token is
present, and the provider's host is on the channel egress allowlist. Turning any
of them off therefore stops the traffic, not just the replies.

A chat's place moves past a message only once the message has been dealt with:
accepted, refused for good, not one to route, or kept for the owner to try
again. One refused for now (a spent budget, a busy database) is read again, and
the messages after it in the same chat wait behind it. While a message can be
neither handled nor kept, as when the database will not open, its chat waits.
"""

from __future__ import annotations

import asyncio
import json
import logging
import secrets
import time
from collections.abc import Awaitable, Callable, Collection
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from fnmatch import fnmatch
from functools import partial
from pathlib import Path
from typing import Any, Protocol

from raiker.channels import secrets as channel_secrets
from raiker.channels.adapters import (
    DISCORD_API,
    SLACK_API,
    DiscordAdapter,
    InboundMessage,
    SlackAdapter,
    TelegramAdapter,
    slack_reason,
)
from raiker.channels.signal_bridge import BridgeStatus

_LOG = logging.getLogger(__name__)

#: How long to wait before looking again while a channel is not set up.
IDLE_SECONDS = 5.0
#: How often Discord and Slack are asked. Both allow more; a person's chat does
#: not need it.
POLL_SECONDS = 3.0
#: After this long with nothing said, they are asked less often.
QUIET_AFTER_SECONDS = 600.0
QUIET_POLL_SECONDS = 10.0
#: How long Telegram may hold one question open before answering "nothing".
TELEGRAM_HOLD_SECONDS = 25
RETRY_INITIAL_SECONDS = 2.0
RETRY_MAX_SECONDS = 60.0
#: A message sent this long before listening began is still read: the owner
#: often writes between testing a channel and turning it on.
BACKLOG_SECONDS = 3600.0
#: How many senders' direct chats are read in one turn. A longer list is read
#: over several turns, each starting where the last one stopped.
SENDERS_PER_TURN = 20
#: How long before a sender whose direct chat could not be found is looked up
#: again. It doubles each time it fails.
LOOKUP_INITIAL_SECONDS = 60.0
LOOKUP_MAX_SECONDS = 3600.0
#: Telegram keeps an update for a day, and may number them afresh after a quiet
#: week, so an older place in its sequence is worth nothing, running or not.
TELEGRAM_PLACE_HOURS = 24
#: The largest answer read from a platform.
MAX_RESPONSE_BYTES = 2_000_000
#: Slack answers newest first, so a backlog is read to its end before any of it
#: is handled. A long one is read over several turns, this many pages in each,
#: and only its oldest messages are held: the rest are read again after them,
#: a part at a time.
SLACK_PAGE_SIZE = 100
SLACK_PAGES_PER_TURN = 20
SLACK_HELD_MESSAGES = 1000
#: How long a chat waits after a spent budget. The budgets are per minute.
BUDGET_WAIT_SECONDS = 20.0
#: How often a message that keeps failing is tried before it is kept for the
#: owner instead, so one the host cannot handle does not silence its chat.
MAX_ATTEMPTS = 5
#: How long finished messages may wait to have their places written together.
PLACES_SECONDS = 1.0
_JITTER = secrets.SystemRandom()

POLLED_CHANNEL_TYPES = ("telegram", "discord", "slack")


class _HideTelegramToken(logging.Filter):
    """httpx logs each request's URL, and Telegram's token is part of its URL."""

    def filter(self, record: logging.LogRecord) -> bool:
        return "api.telegram.org/bot" not in record.getMessage()


logging.getLogger("httpx").addFilter(_HideTelegramToken())


class PollError(Exception):
    """The platform would not answer. ``reason`` is audit vocabulary, never its text."""

    def __init__(self, reason: str, *, retry_after: float = 0.0, waiting: bool = False) -> None:
        super().__init__(reason)
        self.reason = reason
        self.retry_after = retry_after
        #: The owner has something to change; retrying harder will not help.
        self.waiting = waiting


@dataclass(frozen=True)
class _Setup:
    connector_id: str
    senders: tuple[str, ...]
    since: float
    token: str


@dataclass
class _Walk:
    """One Slack backlog being read, from its newest page to its oldest."""

    #: The newest message asked for, when newer ones wait for a later walk.
    until: str = ""
    page: str = ""
    #: The oldest pages so far, newest first, and what they come to.
    held: list[dict[str, dict[str, Any]]] = field(default_factory=list)
    count: int = 0
    #: The newest message and the size of each page let go, newest first.
    passed: list[tuple[str, int]] = field(default_factory=list)

    def add(self, rows: dict[str, dict[str, Any]]) -> None:
        if rows:
            self.held.append(rows)
            self.count += len(rows)
        while self.count > SLACK_HELD_MESSAGES and len(self.held) > 1:
            newest = self.held.pop(0)
            self.count -= len(newest)
            self.passed.append((max(newest, key=float), len(newest)))

    def parts(self) -> list[str]:
        """Where what was let go divides into parts that can be held, newest first."""
        ends: list[str] = []
        size = 0
        for newest, count in reversed(self.passed):
            if ends and size + count <= SLACK_HELD_MESSAGES:
                ends[-1] = newest
                size += count
            else:
                ends.append(newest)
                size = count
        return ends[::-1]


@dataclass
class _Memory:
    """What one listener remembers between questions."""

    token: str = ""
    chats: dict[str, str] = field(default_factory=dict)
    #: Senders with no chat to read: when to look again, by monotonic time, and
    #: how long to wait should that fail too.
    lookups: dict[str, tuple[float, float]] = field(default_factory=dict)
    #: The last message dealt with in each chat. Only :func:`_deliver` moves one
    #: forward; asking never does.
    cursors: dict[str, str] = field(default_factory=dict)
    #: Whose kept places have been asked for, so an idle bot does not ask again.
    recalled: str = ""
    #: When each place was set, by the clock: monotonic time stops in sleep.
    placed: dict[str, float] = field(default_factory=dict)
    #: Chats waiting before a message is tried again, by monotonic time.
    held: dict[str, float] = field(default_factory=dict)
    #: How often the message a chat is waiting on has failed.
    attempts: dict[str, int] = field(default_factory=dict)
    #: Slack backlogs still being read.
    backlogs: dict[str, _Walk] = field(default_factory=dict)
    #: The newest message of each later part of a long Slack backlog, newest first.
    parts: dict[str, list[str]] = field(default_factory=dict)
    #: Which sender is asked first.
    first: int = 0
    #: When anything was last read, by monotonic time.
    heard: float = field(default_factory=time.monotonic)

    def holding(self, chat: str) -> float:
        """Seconds this chat still has to wait."""
        return max(self.held.get(chat, 0.0) - time.monotonic(), 0.0)

    def keep_only(self, senders: Collection[str]) -> None:
        """Forget everyone taken off the list. Their places stay kept on disk."""
        for sender in [sender for sender in self.lookups if sender not in senders]:
            del self.lookups[sender]
        for sender in [sender for sender in self.chats if sender not in senders]:
            chat = self.chats.pop(sender)
            for known in (self.cursors, self.placed, self.held, self.attempts, self.backlogs, self.parts):
                known.pop(chat, None)

    def move(self, chat: str, place: str) -> None:
        self.cursors[chat] = place
        self.placed[chat] = time.time()

    def looking_later(self, sender: str) -> bool:
        return time.monotonic() < self.lookups.get(sender, (0.0, 0.0))[0]

    def found(self, sender: str, chat: str) -> None:
        """What looking a sender's chat up came to: one to read, or none for now."""
        if chat:
            self.chats[sender] = chat
            self.lookups.pop(sender, None)
            return
        wait = self.lookups.get(sender, (0.0, LOOKUP_INITIAL_SECONDS))[1]
        self.lookups[sender] = (time.monotonic() + wait, min(wait * 2, LOOKUP_MAX_SECONDS))


@dataclass(frozen=True)
class _Read:
    """One thing read from a chat, and the place that puts it behind us."""

    chat: str
    cursor: str
    message: InboundMessage | None


@dataclass
class _Answer:
    """What was read, in order, and what stopped the reading, if anything did."""

    reads: list[_Read] = field(default_factory=list)
    error: Exception | None = None


Handler = Callable[[str, InboundMessage], Awaitable[None]]
#: The last message already dealt with in one chat, kept across restarts.
LastSeen = Callable[[str, str], Awaitable[str | None]]

_STATUS: dict[tuple[str, str], BridgeStatus] = {}


def listener_status(workspace_root: str | Path, channel_type: str) -> BridgeStatus:
    """What one listener is doing: ``off``, ``waiting``, ``connecting``,
    ``listening`` or ``unreachable``, with a reason code when there is one."""
    return _STATUS.setdefault((str(workspace_root), channel_type), BridgeStatus())


async def _request(client: Any, method: str, url: str, **kwargs: Any) -> tuple[int, dict[str, str], Any]:
    content = bytearray()
    async with client.stream(method, url, **kwargs) as response:
        async for chunk in response.aiter_bytes():
            content += chunk
            if len(content) > MAX_RESPONSE_BYTES:
                raise PollError("channel_answer_too_large")
    try:
        body = json.loads(content)
    except ValueError:
        body = None
    return response.status_code, dict(response.headers), body


def _retry_after(headers: dict[str, str], default: float = 30.0) -> float:
    try:
        return min(max(float(headers.get("retry-after", default)), 1.0), 300.0)
    except ValueError:
        return default


class _Platform(Protocol):
    async def ask(
        self, client: Any, setup: _Setup, memory: _Memory, last_seen: LastSeen
    ) -> _Answer: ...


async def _each_sender(
    setup: _Setup, memory: _Memory, read: Callable[[str], Awaitable[list[_Read]]]
) -> _Answer:
    """Read every sender's chat, keeping what was read when one of them fails.

    A failure in one chat does not stop the others from being read. One that
    would meet them all (the token, a rate limit, no connection) does, and the
    next turn starts with the sender after it, so none is always left out. The
    same holds for a list longer than one turn reads.
    """
    answer = _Answer()
    count = len(setup.senders)
    for _ in range(min(count, SENDERS_PER_TURN)):
        place = memory.first % count
        sender = setup.senders[place]
        memory.first = place + 1
        try:
            answer.reads += await read(sender)
        except PollError as exc:
            answer.error = exc
            if exc.waiting or exc.retry_after:
                break
        except Exception as exc:  # noqa: BLE001 - handed to the listener, which names it
            answer.error = exc
            break
    return answer


class _Telegram:
    """``getUpdates``: one held-open question, acknowledged by the next one."""

    #: Every chat shares one sequence of updates.
    CHAT = "telegram"

    async def ask(
        self, client: Any, setup: _Setup, memory: _Memory, last_seen: LastSeen
    ) -> _Answer:
        params: dict[str, Any] = {
            "timeout": TELEGRAM_HOLD_SECONDS,
            "allowed_updates": json.dumps(["message", "edited_message"]),
        }
        if time.time() - memory.placed.get(self.CHAT, 0.0) > TELEGRAM_PLACE_HOURS * 3600:
            memory.cursors.pop(self.CHAT, None)
        # Only a start needs the place kept on disk: from then on this listener is
        # the one that moves it, and a place too old to use here is too old there.
        if self.CHAT not in memory.cursors and memory.recalled != setup.connector_id:
            place = await last_seen(setup.connector_id, _place("telegram", setup.token, self.CHAT))
            memory.recalled = setup.connector_id
            if place:
                memory.move(self.CHAT, place)
        if self.CHAT in memory.cursors:
            params["offset"] = memory.cursors[self.CHAT]
        status, headers, body = await _request(
            client, "GET", f"https://api.telegram.org/bot{setup.token}/getUpdates", params=params
        )
        if status in {401, 404}:
            raise PollError("telegram_token_refused", waiting=True)
        if status == 409:
            # Telegram delivers one way at a time. A webhook the owner set is a
            # choice, so it is reported and left alone, never deleted.
            described = str(body.get("description", "")) if isinstance(body, dict) else ""
            raise PollError(
                "telegram_webhook_active" if "webhook" in described.lower() else "telegram_read_elsewhere",
                waiting=True,
            )
        if status == 429:
            raise PollError("telegram_rate_limited", retry_after=_retry_after(headers))
        if status != 200 or not isinstance(body, dict) or not isinstance(body.get("result"), list):
            raise PollError(f"status_{status}")
        updates = [
            update for update in body["result"]
            if isinstance(update, dict) and type(update.get("update_id")) is int
        ]
        return _Answer([
            _Read(self.CHAT, str(update["update_id"] + 1), TelegramAdapter().parse_inbound(update))
            for update in sorted(updates, key=lambda update: int(update["update_id"]))
        ])


class _Discord:
    """Read each allowed sender's direct chat with the bot."""

    async def ask(
        self, client: Any, setup: _Setup, memory: _Memory, last_seen: LastSeen
    ) -> _Answer:
        headers = DiscordAdapter.headers(setup.token)

        async def read(sender: str) -> list[_Read]:
            chat = memory.chats.get(sender)
            if chat is None:
                if memory.looking_later(sender):
                    return []
                status, answered, body = await _request(
                    client, "POST", f"{DISCORD_API}/users/@me/channels",
                    headers=headers, json={"recipient_id": sender},
                )
                self._check(status, answered)
                chat = str(body.get("id") or "") if isinstance(body, dict) else ""
                if status != 200 or not chat.isdigit():
                    # One mistyped id must not silence everyone else.
                    chat = ""
                elif chat not in memory.cursors:
                    # Discord ids are times: milliseconds since 2015, shifted.
                    start = max(int((setup.since - 1_420_070_400) * 1000), 0) << 22
                    memory.cursors[chat] = (
                        await last_seen(setup.connector_id, _place("discord", setup.token, chat)) or str(start)
                    )
                memory.found(sender, chat)
            if not chat or memory.holding(chat):
                return []
            status, answered, body = await _request(
                client, "GET", f"{DISCORD_API}/channels/{chat}/messages",
                headers=headers, params={"after": memory.cursors[chat], "limit": 50},
            )
            self._check(status, answered)
            if status != 200 or not isinstance(body, list):
                raise PollError(f"status_{status}")
            rows = [row for row in body if isinstance(row, dict) and str(row.get("id") or "").isdigit()]
            return [
                _Read(chat, str(row["id"]), DiscordAdapter().parse_inbound({**row, "channel_id": chat}))
                for row in sorted(rows, key=lambda row: int(row["id"]))
            ]

        return await _each_sender(setup, memory, read)

    @staticmethod
    def _check(status: int, headers: dict[str, str]) -> None:
        if status == 401:
            raise PollError("discord_token_refused", waiting=True)
        if status == 429:
            raise PollError("discord_rate_limited", retry_after=_retry_after(headers))
        if status >= 500:
            raise PollError(f"status_{status}")


class _Slack:
    """Read each allowed sender's direct chat with the app."""

    async def ask(
        self, client: Any, setup: _Setup, memory: _Memory, last_seen: LastSeen
    ) -> _Answer:
        async def read(sender: str) -> list[_Read]:
            chat = memory.chats.get(sender)
            if chat is None:
                if memory.looking_later(sender):
                    return []
                opened = await self._call(client, setup.token, "conversations.open", {"users": sender})
                channel = opened.get("channel") if opened else None
                chat = str(channel.get("id") or "") if isinstance(channel, dict) else ""
                if chat and chat not in memory.cursors:
                    memory.cursors[chat] = (
                        await last_seen(setup.connector_id, _place("slack", setup.token, chat))
                        or f"{setup.since:.6f}"
                    )
                memory.found(sender, chat)
            if not chat or memory.holding(chat):
                return []
            return [
                _Read(chat, str(row["ts"]), SlackAdapter().parse_inbound({**row, "channel": chat}))
                for row in await self._history(client, setup.token, chat, memory)
            ]

        return await _each_sender(setup, memory, read)

    async def _history(
        self, client: Any, token: str, chat: str, memory: _Memory
    ) -> list[dict[str, Any]]:
        """What was said since the chat's place, oldest first, once it is all read.

        Slack answers newest first, so handling a page before the ones behind it
        would move the place past older messages. Until the last page is read
        this answers nothing and remembers where it was, so a long backlog or a
        rate limit continues rather than starting again.

        Of a backlog longer than is held, only the oldest messages are answered.
        Where the rest divides is remembered, so each later part is asked for on
        its own instead of through everything newer than it.
        """
        place = memory.cursors[chat]
        parts = memory.parts.setdefault(chat, [])
        while parts and float(parts[-1]) <= float(place):
            parts.pop()
        walk = memory.backlogs.setdefault(chat, _Walk(until=parts[-1] if parts else ""))
        for _ in range(SLACK_PAGES_PER_TURN):
            form = {"channel": chat, "oldest": place, "limit": str(SLACK_PAGE_SIZE)}
            if walk.until:
                # Slack leaves out the message at ``latest`` itself.
                form["latest"] = f"{Decimal(walk.until) + Decimal('0.000001'):f}"
            if walk.page:
                form["cursor"] = walk.page
            try:
                answer = await self._call(client, token, "conversations.history", form)
            except PollError as exc:
                if not exc.retry_after:
                    # The page itself may be what Slack no longer accepts.
                    memory.backlogs.pop(chat, None)
                raise
            if answer is None:
                raise PollError("slack_history_unavailable")
            found = answer.get("messages")
            rows = {}
            for row in found if isinstance(found, list) else ():
                with suppress(AttributeError, KeyError, TypeError, ValueError):
                    float(row["ts"])
                    rows[str(row["ts"])] = row
            walk.add(rows)
            following = answer.get("response_metadata")
            walk.page = str(following.get("next_cursor") or "") if isinstance(following, dict) else ""
            if not walk.page:
                memory.backlogs.pop(chat, None)
                parts += walk.parts()
                held = {ts: row for page in walk.held for ts, row in page.items()}
                if walk.until and not held:
                    # What was here has been deleted since. On to the next part.
                    parts.pop()
                return [held[ts] for ts in sorted(held, key=float)]
        return []

    @staticmethod
    async def _call(client: Any, token: str, method: str, form: dict[str, str]) -> dict[str, Any] | None:
        """The answer, or ``None`` when only this one sender cannot be reached."""
        status, headers, body = await _request(
            client, "POST", f"{SLACK_API}/{method}",
            headers={"Authorization": f"Bearer {token}"}, data=form,
        )
        if status == 429:
            raise PollError("slack_rate_limited", retry_after=_retry_after(headers))
        if status != 200 or not isinstance(body, dict):
            raise PollError(f"status_{status}")
        if body.get("ok") is True:
            return body
        reason = slack_reason(body.get("error"))
        if reason == "slack_recipient_unknown":
            return None
        raise PollError(reason, waiting=reason in {"slack_token_refused", "slack_scope_missing"})


_PLATFORMS: dict[str, _Platform] = {"telegram": _Telegram(), "discord": _Discord(), "slack": _Slack()}


def _place(channel_type: str, token: str, chat: str) -> str:
    """The name a chat's place is kept under, which is how its events begin.

    Every Telegram chat shares its bot's sequence, so there the bot is named, by
    the public id its token starts with.
    """
    return f"{channel_type}:{token.partition(':')[0] if channel_type == 'telegram' else chat}:"


def _place_hours(prefix: str) -> int | None:
    """How long a place kept under this name is good for; ``None`` is always."""
    return TELEGRAM_PLACE_HOURS if prefix.startswith("telegram:") else None


def _pause(setup: _Setup, memory: _Memory) -> float:
    """How long to leave Discord or Slack before asking again.

    A list of senders read in turns, or a backlog part read, is not quiet.
    """
    quiet = time.monotonic() - memory.heard >= QUIET_AFTER_SECONDS
    if quiet and len(setup.senders) <= SENDERS_PER_TURN and not memory.backlogs and not any(memory.parts.values()):
        return QUIET_POLL_SECONDS
    return POLL_SECONDS


def _epoch(value: object) -> float:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


class _Host:
    """The store and gates one listener reads, opened once and read afresh each time.

    Opening either checks the folders and the schema, which is too much to do
    every three seconds. Only the opening is kept: every setting is still read
    from the database on each call. Used off the event loop.
    """

    def __init__(self, workspace_root: str | Path) -> None:
        from raiker.control.service import RuntimeControlService
        from raiker.storage.sqlite import SQLiteStore

        self.store = SQLiteStore(workspace_root)
        self.control = RuntimeControlService(workspace_root)

    def keep(self, setup: _Setup, message: InboundMessage, error_class: str, attempts: int) -> None:
        """Keep a message that could not be handled, for the owner to try again."""
        from raiker.events.types import make_event
        from raiker.events.writer import EventLogWriter

        if message.sender_id not in setup.senders or message.event_id is None:
            # It would have been refused; a stranger's words are not kept.
            return
        failed_id = self.store.keep_failed_channel_message(
            setup.connector_id,
            event_key=message.event_id,
            sender_id=message.sender_id,
            sender_label=message.sender_label,
            conversation_scope=message.conversation_scope,
            text=message.text,
            error_class=error_class,
            attempts=attempts,
        )
        if failed_id is not None:
            with suppress(Exception):  # it is kept; the record of that is extra
                EventLogWriter(self.store).append(make_event(
                    session_id="channels",
                    turn_id=None,
                    event_type="channel_message_kept",
                    actor="channel_receiver",
                    payload={
                        "failed_id": failed_id,
                        "connector_id": setup.connector_id,
                        "error_class": error_class,
                        "attempts": attempts,
                    },
                ))

    def last_seen(self, connector_id: str, prefix: str) -> str | None:
        place = self.store.channel_read_place(connector_id, prefix, within_hours=_place_hours(prefix))
        if place is not None:
            return place
        # Written before places were kept.
        key = self.store.latest_channel_inbound_event(connector_id, prefix)
        return key[len(prefix):] if key else None


def _read_setup(host: _Host, channel_type: str) -> _Setup | tuple[str, str | None]:
    """What to listen with, or the ``(state, reason)`` that says why not."""
    from raiker.runtime.executors.sandbox import channel_egress_allowlist

    store = host.store
    pairing = next(
        (
            row for row in store.list_channel_pairings()
            if str(row.get("channel_type") or "") == channel_type and bool(row.get("enabled"))
        ),
        None,
    )
    if pairing is None:
        return "off", None
    gate = host.control.get_capability_gate(
        "external_channel_runtime", str(pairing.get("paired_by") or "") or None
    )
    if gate is None or not gate.runtime_enabled:
        return "waiting", "disabled_by_capability_gate"
    token = channel_secrets.token(store, channel_type)
    if not token:
        return "waiting", f"{channel_type}_bot_token_missing"
    secret = channel_secrets.secret_for(channel_type)
    if secret is None or not any(
        fnmatch(secret.host, pattern) for pattern in channel_egress_allowlist(store)
    ):
        return "waiting", "egress_denied"
    try:
        senders = [str(entry) for entry in json.loads(pairing.get("sender_allowlist_json") or "[]")]
    except (ValueError, TypeError):
        senders = []
    now = time.time()
    return _Setup(
        connector_id=str(pairing["connector_id"]),
        senders=tuple(senders),
        since=max(_epoch(pairing.get("last_test_at")), now - BACKLOG_SECONDS),
        token=token,
    )


async def _keep(host: _Host, setup: _Setup, message: InboundMessage, error_class: str, attempts: int) -> None:
    await asyncio.to_thread(host.keep, setup, message, error_class, attempts)


async def _remember(host: _Host, setup: _Setup, channel_type: str, places: dict[str, str]) -> None:
    """Keep the chats' places for the next start, so what is done with stays done."""
    try:
        await asyncio.to_thread(
            host.store.keep_channel_read_places,
            setup.connector_id,
            {_place(channel_type, setup.token, chat): place for chat, place in places.items()},
            within_hours=_place_hours(f"{channel_type}:"),
        )
    except Exception as exc:  # noqa: BLE001 - at worst it is read again, and a repeat is not run
        _LOG.warning("a chat's place could not be kept: %s", type(exc).__name__)


async def _kept(
    keep: Callable[[InboundMessage, str, int], Awaitable[None]],
    message: InboundMessage,
    error_class: str,
    attempts: int,
) -> bool:
    try:
        await keep(message, error_class, attempts)
    except Exception as exc:  # noqa: BLE001 - the message stays where it is and is read again
        _LOG.warning("a message could be neither handled nor kept: %s", type(exc).__name__)
        return False
    _LOG.warning("a message was kept for the owner after %d tries: %s", attempts, error_class)
    return True


async def _deliver(
    memory: _Memory,
    reads: list[_Read],
    handle: Callable[[InboundMessage], Awaitable[None]],
    keep: Callable[[InboundMessage, str, int], Awaitable[None]],
    remember: Callable[[dict[str, str]], Awaitable[None]],
    status: BridgeStatus,
    stop: asyncio.Event,
) -> None:
    """Hand over what was read, moving each chat's place only past what is done.

    Places are written together, about once a second and at the end. A crash in
    between reads those messages again, and one already accepted is known by its
    event and not run twice. One kept for the owner is written at once: they may
    discard it, and then nothing else would say it is done with.
    """
    done: dict[str, str] = {}
    try:
        await _hand_over(memory, reads, handle, keep, remember, status, stop, done)
    finally:
        if done:
            await remember(done)


async def _hand_over(
    memory: _Memory,
    reads: list[_Read],
    handle: Callable[[InboundMessage], Awaitable[None]],
    keep: Callable[[InboundMessage, str, int], Awaitable[None]],
    remember: Callable[[dict[str, str]], Awaitable[None]],
    status: BridgeStatus,
    stop: asyncio.Event,
    done: dict[str, str],
) -> None:
    """:func:`_deliver`'s work. ``done`` is left holding the places not yet written."""
    from fastapi import HTTPException

    waiting: set[str] = set()
    written = time.monotonic()
    for read in reads:
        if stop.is_set():
            # Unhandled, so unmoved: the next start reads it again.
            return
        if read.chat in waiting:
            continue
        kept = False
        # Another bot, or Raiker's own reply read back, is passed over.
        if read.message is not None and not read.message.from_bot:
            if read.chat not in memory.held:
                status.received += 1
            try:
                await handle(read.message)
            except Exception as exc:  # noqa: BLE001 - one message must not end the listener
                refused = exc.status_code if isinstance(exc, HTTPException) else 500
                if refused == 429:
                    waiting.add(read.chat)
                    memory.held[read.chat] = time.monotonic() + BUDGET_WAIT_SECONDS
                    continue
                # Any other refusal is the inbound path's final answer and is
                # already on the record. A failure is not an answer: the
                # message is tried again, then kept for the owner. When it
                # cannot be kept either, the database is what is failing.
                if refused >= 500:
                    failed = memory.attempts.get(read.chat, 0) + 1
                    # By type only: the text could carry what the sender wrote.
                    kept = failed >= MAX_ATTEMPTS and await _kept(keep, read.message, type(exc).__name__, failed)
                    if not kept:
                        memory.attempts[read.chat] = failed
                        waiting.add(read.chat)
                        memory.held[read.chat] = time.monotonic() + min(
                            RETRY_INITIAL_SECONDS * 2 ** min(failed - 1, 10), RETRY_MAX_SECONDS
                        )
                        continue
        memory.move(read.chat, read.cursor)
        memory.attempts.pop(read.chat, None)
        memory.held.pop(read.chat, None)
        done[read.chat] = read.cursor
        if kept or time.monotonic() - written >= PLACES_SECONDS:
            await remember(dict(done))
            done.clear()
            written = time.monotonic()


async def run(
    workspace_root: str | Path,
    channel_type: str,
    handle: Handler,
    stop: asyncio.Event,
    *,
    client_factory: Callable[[], Any] | None = None,
) -> None:
    """Listen on one channel type until ``stop`` is set."""
    import httpx

    platform = _PLATFORMS[channel_type]
    status = listener_status(workspace_root, channel_type)
    memory = _Memory()
    backoff = RETRY_INITIAL_SECONDS
    # Redirects stay off (httpx's default): a token goes to its provider or nowhere.
    factory = client_factory or (
        lambda: httpx.AsyncClient(timeout=httpx.Timeout(15.0, read=TELEGRAM_HOLD_SECONDS + 10.0))
    )

    host: _Host | None = None

    async def last_seen(connector_id: str, prefix: str) -> str | None:
        assert host is not None  # set before any platform is asked
        return await asyncio.to_thread(host.last_seen, connector_id, prefix)

    async def wait(seconds: float) -> None:
        with suppress(asyncio.TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=seconds)

    async with factory() as client:
        while not stop.is_set():
            try:
                if host is None:
                    host = await asyncio.to_thread(_Host, workspace_root)
                setup = await asyncio.to_thread(_read_setup, host, channel_type)
            except Exception:  # noqa: BLE001 - a locked or migrating store is a later try
                host = None
                await wait(IDLE_SECONDS)
                continue
            if isinstance(setup, tuple):
                status.set(*setup)
                memory = _Memory()
                await wait(IDLE_SECONDS)
                continue
            if setup.token != memory.token:
                # Another bot has other chats and its own sequence.
                memory = _Memory(token=setup.token)
                status.set("connecting")
            memory.keep_only(setup.senders)
            try:
                asking = asyncio.create_task(platform.ask(client, setup, memory, last_seen))
                stopping = asyncio.create_task(stop.wait())
                try:
                    await asyncio.wait({asking, stopping}, return_when=asyncio.FIRST_COMPLETED)
                    if not asking.done():
                        break
                    answer = asking.result()
                finally:
                    for task in (asking, stopping):
                        if not task.done():
                            task.cancel()
                            with suppress(asyncio.CancelledError, Exception):
                                await task

                if answer.error is None and not memory.attempts:
                    status.set("listening")
                if answer.reads:
                    memory.heard = time.monotonic()
                # Whatever was read is delivered even when a later chat failed.
                await _deliver(
                    memory, answer.reads, partial(handle, setup.connector_id),
                    partial(_keep, host, setup), partial(_remember, host, setup, channel_type), status, stop,
                )
                if answer.error is not None:
                    raise answer.error
            except PollError as exc:
                status.set("waiting" if exc.waiting else "unreachable", exc.reason)
                if exc.waiting:
                    # Ask afresh next time, so a corrected id or token is noticed.
                    memory.chats.clear()
                    memory.lookups.clear()
                await wait(exc.retry_after or (RETRY_MAX_SECONDS / 2 if exc.waiting else backoff))
                backoff = min(backoff * 2, RETRY_MAX_SECONDS)
                continue
            except Exception as exc:  # noqa: BLE001 - every other failure is a later try
                # The type only: an httpx message can carry the URL, and
                # Telegram's URL carries the token.
                status.set("unreachable", type(exc).__name__)
                await wait(backoff + backoff * 0.2 * _JITTER.random())
                backoff = min(backoff * 2, RETRY_MAX_SECONDS)
                continue
            backoff = RETRY_INITIAL_SECONDS
            status.set("listening", "message_waiting" if memory.attempts else None)
            if channel_type != "telegram":
                await wait(_pause(setup, memory))
            elif memory.holding(_Telegram.CHAT):
                await wait(memory.holding(_Telegram.CHAT))
    status.set("off")
