"""One adapter per channel type, resolved from a table.

The reference webhook and Telegram were an ``if channel_type == "telegram"``
inside :class:`ExternalChannelExecutor`. That works for two and stops working at
three, which is the point at which every messaging product has had to answer the
same question.

The answer is a table keyed by channel type: each entry owns its own wire format,
and the executor owns everything that is not wire format. What an adapter
deliberately does *not* grow is the surface of a chat client — streaming message
edits, typing indicators, media caches, inline keyboards. A Raiker channel is a
governed relay whose default routing is ``record_only`` and whose content is
untrusted by definition; every one of those features would need its own
governance answer before it could ship, and none of them is what a relay is for.

So an adapter here answers exactly two questions, and nothing else:

* **outbound** — what URL and body does one message become for this platform?
* **inbound** — what did this platform's webhook payload actually say?

Everything that decides whether a message is *allowed* — the capability gate,
the egress allowlist, the pairing, the sender allowlist, the per-sender budget,
the redaction, the audit event, the owner's stored routing choice — lives
outside and applies identically to every adapter. An adapter cannot widen any of
it, which is why adding one is a small, reviewable thing.
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Protocol

from typing_extensions import TypedDict

from raiker.channels.secrets import signal_port
from raiker.channels.secrets import token as channel_token

if TYPE_CHECKING:
    from raiker.storage.sqlite import SQLiteStore


@dataclass(frozen=True)
class OutboundRequest:
    """One delivery, ready for the transport."""

    url: str
    body: bytes
    headers: dict[str, str]
    #: Whether Raiker signs the body itself. False when the provider
    #: authenticates the request some other way (Telegram: a token in the URL),
    #: so an unsigned delivery there is correct rather than a missing control.
    signed: bool = False


@dataclass(frozen=True)
class AdapterRefusal:
    """The adapter cannot build a delivery, and says why in audit vocabulary."""

    reason_code: str
    summary: str


@dataclass(frozen=True)
class InboundMessage:
    """What a webhook payload turned out to be saying."""

    sender_id: str
    text: str
    #: UX-MSG-05 — where the message was said: ``direct`` for a one-to-one
    #: chat, ``group`` for a group or channel, ``endpoint`` for a transport
    #: that has no notion of either (the reference webhook).
    conversation_scope: str = "endpoint"
    #: Authored by another bot. Never routed: two automated parties answering
    #: each other is the loop the messaging contract names.
    from_bot: bool = False
    #: DEC-14 step 4 — the provider's own id for this delivery, when it has
    #: one. A re-send of the same update carries the same id, which is how the
    #: receiver tells a retry from a second message.
    event_id: str | None = None
    #: DEC-14 step 3 — what the sender calls themselves on the channel, when
    #: the transport says. Set by the sender, so it is a label to show beside
    #: the id, never something to authorise by.
    sender_label: str | None = None


class ChannelCapabilities(TypedDict):
    """DEC-14 step 1 — what one channel type can carry, declared by its adapter.

    Declared rather than discovered so the Messaging page can say what a channel
    will and will not do before it is set up, and so the executor can refuse a
    reply the platform would reject instead of finding out from a failed send.
    Every rich feature is ``False`` on purpose: a Raiker channel is a governed
    text relay, and each of those would need its own governance answer before it
    could ship (see the module docstring).
    """

    #: Where a message can come from: one-to-one chats, group chats, and threads
    #: inside either.
    direct_messages: bool
    group_chats: bool
    threads: bool
    #: Rich features this build does not carry on this channel.
    streaming: bool
    media: bool
    reactions: bool
    edits_and_deletes: bool
    buttons: bool
    typing_indicator: bool
    #: The longest reply, in characters, this channel accepts. A longer one is
    #: refused with this number rather than cut short or sent to fail.
    max_text_chars: int
    #: How many messages one reply may be sent as. Above one, a long reply is
    #: split at line ends instead of refused.
    max_messages: int
    #: How the channel authenticates, in words.
    authentication: str


class ChannelAdapter(Protocol):
    channel_type: str
    capabilities: ChannelCapabilities

    def outbound(
        self, *, connector_id: str, pairing: dict[str, Any], arguments: dict[str, Any],
        text: str, delivered_at: str, delivery_id: str, token: str | None = None,
    ) -> OutboundRequest | AdapterRefusal: ...

    def provider_message_id(self, response_body: bytes) -> str | None:
        """DEC-14 step 7 — the platform's own id for a delivered message, or ``None``.

        Read from the response and kept on the receipt; nothing else of the
        response is kept.
        """
        ...

    def parse_inbound(self, payload: dict[str, Any]) -> InboundMessage | None:
        """``None`` for a payload that is not a message and never will be."""
        ...


# ── Telegram ──────────────────────────────────────────────────────────────────

TELEGRAM_HOST = "api.telegram.org"


#: Telegram's own limit on one ``sendMessage`` text.
TELEGRAM_MAX_TEXT_CHARS = 4096


class TelegramAdapter:
    channel_type = "telegram"
    capabilities: ChannelCapabilities = {
        "direct_messages": True,
        "group_chats": True,
        "threads": False,
        "streaming": False,
        "media": False,
        "reactions": False,
        "edits_and_deletes": False,
        "buttons": False,
        "typing_indicator": False,
        "max_text_chars": TELEGRAM_MAX_TEXT_CHARS,
        "max_messages": 1,
        "authentication": "A bot token, kept encrypted in Raiker or read from this host's environment",
    }

    def outbound(
        self, *, connector_id: str, pairing: dict[str, Any], arguments: dict[str, Any],
        text: str, delivered_at: str, delivery_id: str, token: str | None = None,
    ) -> OutboundRequest | AdapterRefusal:
        token = token or channel_token(None, "telegram")
        if not token:
            return AdapterRefusal(
                "telegram_bot_token_missing",
                "Telegram delivery refused: no bot token is saved in Messaging or set as "
                "RAIKER_TELEGRAM_BOT_TOKEN.",
            )
        chat_id = str(
            arguments.get("chat_id") or pairing.get("owner_sender_id") or ""
        ).strip()
        if not chat_id:
            return AdapterRefusal(
                "telegram_chat_id_missing",
                "Telegram delivery refused: no chat_id given and the pairing has no "
                "bound owner sender.",
            )
        # Built here, never taken from the action: an action argument is a thing a
        # model can propose, and a proposed URL plus an owner's bot token is a
        # credential-exfiltration primitive. The token also sits in the *path*,
        # which is why `post_url` reports only scheme and host on a bad URL.
        return OutboundRequest(
            url=f"https://{TELEGRAM_HOST}/bot{token}/sendMessage",
            body=json.dumps({"chat_id": chat_id, "text": text}, sort_keys=True).encode(
                "utf-8"
            ),
            headers={"X-Raiker-Delivered-At": delivered_at},
            # Telegram authenticates the token in the URL rather than a body HMAC,
            # so there is nothing for Raiker to sign and no control missing.
            # Its Bot API takes no idempotency key, which is why a delivery the
            # host stopped mid-send is reviewed rather than sent again.
            signed=False,
        )

    def provider_message_id(self, response_body: bytes) -> str | None:
        """``{"ok": true, "result": {"message_id": 123}}`` → ``"123"``."""
        result = _json_object(response_body).get("result")
        return _clean_provider_id(result.get("message_id")) if isinstance(result, dict) else None

    def parse_inbound(self, payload: dict[str, Any]) -> InboundMessage | None:
        message = payload.get("message") or payload.get("edited_message") or {}
        if not isinstance(message, dict):
            return None
        sender = message.get("from")
        sender_id = (
            str(sender.get("id"))
            if isinstance(sender, dict) and sender.get("id") is not None
            else ""
        )
        text = message.get("text")
        if not sender_id or not isinstance(text, str) or not text.strip():
            return None
        chat = message.get("chat")
        chat_type = str(chat.get("type") or "") if isinstance(chat, dict) else ""
        return InboundMessage(
            sender_id=sender_id,
            text=text,
            conversation_scope="direct" if chat_type == "private" else "group",
            from_bot=bool(isinstance(sender, dict) and sender.get("is_bot")),
            event_id=_telegram_event_id(payload),
            sender_label=_telegram_sender_label(sender),
        )


def _telegram_sender_label(sender: object) -> str | None:
    """``@username`` when the sender has one, else their first and last name."""
    if not isinstance(sender, dict):
        return None
    username = sender.get("username")
    if isinstance(username, str) and username.strip():
        return f"@{username.strip()}"
    names = [
        str(sender.get(part)).strip()
        for part in ("first_name", "last_name")
        if isinstance(sender.get(part), str) and str(sender.get(part)).strip()
    ]
    return " ".join(names) or None


#: The longest provider message id kept, and the characters it may hold. An id
#: is the platform's reference, not content; anything else is not kept.
_PROVIDER_ID_MAX = 128
_PROVIDER_ID_CHARS = frozenset(
    "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_.:"
)


def _clean_provider_id(value: object) -> str | None:
    """A provider id as text, or ``None`` when it is not a plain short id."""
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        return None
    text = str(value).strip()
    if not text or len(text) > _PROVIDER_ID_MAX or not set(text) <= _PROVIDER_ID_CHARS:
        return None
    return text


def _json_object(response_body: bytes) -> dict[str, Any]:
    try:
        parsed = json.loads(response_body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _telegram_event_id(payload: dict[str, Any]) -> str | None:
    """``update_id`` — Telegram's sequence number for one update, retries included."""
    update_id = payload.get("update_id")
    if isinstance(update_id, int) and not isinstance(update_id, bool):
        return f"update:{update_id}"
    return None


# ── The reference webhook ─────────────────────────────────────────────────────


#: The longest reply Raiker sends to an owner's webhook. The receiver is the
#: owner's own, so this is Raiker's bound rather than a platform's: one delivery
#: stays a message, not a document.
WEBHOOK_MAX_TEXT_CHARS = 32_000


class WebhookAdapter:
    """Raiker's own shape, signed by Raiker because the receiver is the owner's."""

    channel_type = "webhooks"
    capabilities: ChannelCapabilities = {
        "direct_messages": False,
        "group_chats": False,
        "threads": False,
        "streaming": False,
        "media": False,
        "reactions": False,
        "edits_and_deletes": False,
        "buttons": False,
        "typing_indicator": False,
        "max_text_chars": WEBHOOK_MAX_TEXT_CHARS,
        "max_messages": 1,
        "authentication": "An HMAC signature on each delivery, when the outbound secret is set",
    }

    def outbound(
        self, *, connector_id: str, pairing: dict[str, Any], arguments: dict[str, Any],
        text: str, delivered_at: str, delivery_id: str, token: str | None = None,
    ) -> OutboundRequest | AdapterRefusal:
        from raiker.runtime.executors.channels import sign_delivery

        # UX-MSG-04 — the destination is part of the pairing, set by the owner
        # out of band, and never an argument. A delivery that could name its own
        # URL tested whatever was typed into a form rather than the channel, and
        # is the same exfiltration shape the Telegram comment above refuses.
        url = str(pairing.get("delivery_url") or "").strip()
        if not url:
            return AdapterRefusal(
                "channel_destination_missing",
                "Channel delivery denied: this channel has no delivery destination.",
            )
        body = json.dumps(
            {
                "text": text, "connector_id": connector_id, "delivered_at": delivered_at,
                "delivery_id": delivery_id,
            },
            sort_keys=True,
        ).encode("utf-8")
        signature, signed = sign_delivery(body)
        # DEC-12 step 4 — the delivery's receipt id is its idempotency key, so a
        # receiver that deduplicates can tell a second copy of one delivery from
        # a second message. Raiker never sends one again on its own; the key is
        # for a copy the network or a deliberate resend produces.
        headers = {"X-Raiker-Delivered-At": delivered_at, "Idempotency-Key": delivery_id}
        if signed:
            headers["X-Raiker-Signature"] = signature
        return OutboundRequest(url=url, body=body, headers=headers, signed=signed)

    def provider_message_id(self, response_body: bytes) -> str | None:
        """The owner's receiver may answer ``{"id": …}`` or ``{"message_id": …}``."""
        parsed = _json_object(response_body)
        return _clean_provider_id(parsed.get("message_id", parsed.get("id")))

    def parse_inbound(self, payload: dict[str, Any]) -> InboundMessage | None:
        sender_id = str(payload.get("sender_id") or "").strip()
        text = payload.get("text")
        if not sender_id or not isinstance(text, str):
            return None
        return InboundMessage(sender_id=sender_id, text=text)


# ── Signal ────────────────────────────────────────────────────────────────────
#
# Signal has no bot API. Raiker talks to an owner-run
# ``signal-cli`` linked as a secondary device on the owner's phone and started
# in HTTP daemon mode (``signal-cli --account +1… daemon --http 127.0.0.1:8080``):
# a reply is one JSON-RPC ``send`` to ``/api/v1/rpc``, and messages arrive on
# the daemon's Server-Sent Events stream at ``/api/v1/events``
# (:mod:`raiker.channels.signal_bridge`). Raiker never holds Signal keys: the
# linked device and its keys are signal-cli's.

#: The daemon Raiker talks to when ``RAIKER_SIGNAL_HTTP_URL`` is unset, and the
#: default ``signal-cli daemon --http`` address.
SIGNAL_DEFAULT_HTTP_URL = "http://127.0.0.1:8080"

#: Signal's own limit on one message body.
SIGNAL_MAX_TEXT_CHARS = 8000

#: How a group chat is written as a recipient, so one id names either kind.
SIGNAL_GROUP_PREFIX = "group:"


def signal_account(store: SQLiteStore | None = None) -> str:
    """The Signal number signal-cli is linked as (E.164), or empty when unset."""
    return channel_token(store, "signal")


def signal_is_managed(number: str) -> bool:
    """Whether Raiker runs the daemon: the number was linked or chosen in Raiker.

    An operator who set the number or an address runs their own.
    """
    return bool(number) and not any(
        os.environ.get(name, "").strip() for name in ("RAIKER_SIGNAL_ACCOUNT", "RAIKER_SIGNAL_HTTP_URL")
    )


def signal_http_url(number: str = "") -> str | None:
    """The signal-cli daemon's base URL, or ``None`` when it is not on this machine.

    The daemon's HTTP interface has no authentication: anyone who can reach it
    can send as the owner. So Raiker only talks to one on loopback, and an
    address elsewhere is refused rather than trusted.
    """
    from urllib.parse import urlsplit

    if signal_is_managed(number):
        return f"http://127.0.0.1:{signal_port(number)}"
    raw = (os.environ.get("RAIKER_SIGNAL_HTTP_URL", "").strip() or SIGNAL_DEFAULT_HTTP_URL).rstrip("/")
    parts = urlsplit(raw)
    if (
        parts.scheme != "http"
        or parts.hostname not in {"127.0.0.1", "localhost", "::1"}
        or parts.username is not None
        or parts.password is not None
        or parts.path not in {"", "/"}
    ):
        return None
    return raw


class SignalAdapter:
    """One owner-run signal-cli daemon, reached over loopback JSON-RPC."""

    channel_type = "signal"

    def __init__(self, account: str = "") -> None:
        #: The linked number, when the caller has read it from the vault.
        self._account = account

    capabilities: ChannelCapabilities = {
        "direct_messages": True,
        "group_chats": True,
        "threads": False,
        "streaming": False,
        "media": False,
        "reactions": False,
        "edits_and_deletes": False,
        "buttons": False,
        "typing_indicator": False,
        "max_text_chars": SIGNAL_MAX_TEXT_CHARS,
        "max_messages": 1,
        "authentication": "signal-cli linked to your phone as a device, on this machine only",
    }

    def outbound(
        self, *, connector_id: str, pairing: dict[str, Any], arguments: dict[str, Any],
        text: str, delivered_at: str, delivery_id: str, token: str | None = None,
    ) -> OutboundRequest | AdapterRefusal:
        account = token or signal_account()
        if not account:
            return AdapterRefusal(
                "signal_account_missing",
                "Signal delivery refused: no Signal account is linked in Raiker or set as RAIKER_SIGNAL_ACCOUNT.",
            )
        base = signal_http_url(account)
        if base is None:
            return AdapterRefusal(
                "signal_bridge_not_local",
                "Signal delivery refused: RAIKER_SIGNAL_HTTP_URL must be an http:// address on "
                "this machine, because signal-cli's HTTP daemon has no authentication.",
            )
        # The recipient is the pairing's owner unless the action names one, and
        # one named by an action is still checked against the sender allowlist:
        # a model can propose a recipient, but only one the owner allowed.
        recipient = str(arguments.get("chat_id") or pairing.get("owner_sender_id") or "").strip()
        if not recipient:
            return AdapterRefusal(
                "signal_recipient_missing",
                "Signal delivery refused: no recipient given and the pairing has no bound owner sender.",
            )
        if arguments.get("chat_id") and recipient != str(pairing.get("owner_sender_id") or ""):
            try:
                allowed = set(json.loads(pairing.get("sender_allowlist_json") or "[]"))
            except (ValueError, TypeError):
                allowed = set()
            if recipient not in allowed:
                return AdapterRefusal(
                    "signal_recipient_not_allowlisted",
                    "Signal delivery refused: the recipient is not on this channel's sender allowlist.",
                )
        params: dict[str, Any] = {"account": account, "message": text}
        if recipient.startswith(SIGNAL_GROUP_PREFIX):
            params["groupId"] = recipient[len(SIGNAL_GROUP_PREFIX):]
        else:
            params["recipient"] = [recipient]
        body = json.dumps(
            {"jsonrpc": "2.0", "method": "send", "params": params, "id": delivery_id},
            sort_keys=True,
        ).encode("utf-8")
        return OutboundRequest(
            url=f"{base}/api/v1/rpc",
            body=body,
            headers={"Content-Type": "application/json", "X-Raiker-Delivered-At": delivered_at},
            # signal-cli is reached on loopback and holds the owner's keys; the
            # Signal protocol end to end is what protects the message, not a
            # body signature Raiker could add.
            signed=False,
        )

    def provider_message_id(self, response_body: bytes) -> str | None:
        """``{"result": {"timestamp": 1730…}}`` → the sent message's timestamp.

        Signal names a message by its sender and timestamp; a reply quoting it
        carries the same number back.
        """
        result = _json_object(response_body).get("result")
        return _clean_provider_id(result.get("timestamp")) if isinstance(result, dict) else None

    def delivery_error(self, response_body: bytes) -> str | None:
        """A JSON-RPC answer is HTTP 200 even when nothing was sent; read what it says.

        Returns a reason code when the daemon reported an error or any recipient
        was not delivered to, else ``None``.
        """
        parsed = _json_object(response_body)
        if "error" in parsed:
            error = parsed.get("error")
            message = str(error.get("message", "")) if isinstance(error, dict) else str(error)
            return "signal_rate_limited" if "rate" in message.lower() else "signal_send_failed"
        result = parsed.get("result")
        results = result.get("results") if isinstance(result, dict) else None
        for item in results if isinstance(results, list) else ():
            if not isinstance(item, dict):
                continue
            kind = str(item.get("type") or "")
            if kind == "RATE_LIMIT_FAILURE":
                return "signal_rate_limited"
            if (kind and kind != "SUCCESS") or ("success" in item and not item.get("success")):
                return "signal_recipient_failed"
        if not isinstance(result, dict):
            return "signal_send_failed"
        return None

    def parse_inbound(self, payload: dict[str, Any]) -> InboundMessage | None:
        """One signal-cli envelope, as the SSE stream or ``receive`` carries it.

        Only a text message becomes a message. Receipts, typing notices, stories
        and reactions do not; an edit is read as its new text. Of what the linked
        account itself sent, only a note the owner wrote to themselves counts:
        what they write to other people is not for Raiker.
        """
        envelope = payload.get("envelope", payload)
        if not isinstance(envelope, dict):
            return None
        sender = str(
            envelope.get("sourceNumber") or envelope.get("sourceUuid") or envelope.get("source") or ""
        ).strip()
        account = self._account or signal_account()
        if not sender:
            return None
        data = envelope.get("dataMessage")
        if account and sender == account:
            # signal-cli is not sent its own messages, so a synced note to self
            # was typed on another of the owner's devices.
            sync = envelope.get("syncMessage")
            data = sync.get("sentMessage") if isinstance(sync, dict) else None
            if not isinstance(data, dict) or account not in (
                data.get("destinationNumber"), data.get("destination")
            ):
                return None
        if not isinstance(data, dict):
            edit = envelope.get("editMessage")
            data = edit.get("dataMessage") if isinstance(edit, dict) else None
        if not isinstance(data, dict):
            return None
        text = data.get("message")
        if not isinstance(text, str) or not text.strip():
            return None
        group = data.get("groupInfo")
        group_id = str(group.get("groupId") or "") if isinstance(group, dict) else ""
        timestamp = envelope.get("timestamp")
        # Signal names a message by its sender and timestamp. The key is a
        # digest of both, so a phone number is not kept as an event id.
        event_id = (
            "signal:" + hashlib.sha256(f"{sender}:{timestamp}".encode()).hexdigest()[:40]
            if isinstance(timestamp, int) and not isinstance(timestamp, bool)
            else None
        )
        name = envelope.get("sourceName")
        return InboundMessage(
            sender_id=sender,
            text=text,
            conversation_scope="group" if group_id else "direct",
            # signal-cli does not mark automated accounts; the loop guard and
            # the owner's sender allowlist are what stop two bots talking.
            from_bot=False,
            event_id=event_id,
            sender_label=name.strip()[:80] if isinstance(name, str) and name.strip() else None,
        )


# ── Discord and Slack ─────────────────────────────────────────────────────────
#
# Both are reached outward only, with one bot token over HTTPS, and only in the
# direct chat between the bot and an allowed sender. Raiker opens that chat by
# the sender's id and reads it (:mod:`raiker.channels.poll_bridge`), so it never
# joins a server's or workspace's channels and needs no public address.

DISCORD_API = "https://discord.com/api/v10"
#: Discord's own limit on one message.
DISCORD_MAX_TEXT_CHARS = 2000
#: A reply is split into at most this many; a longer one is refused.
DISCORD_MAX_MESSAGES = 10
#: Discord refuses a request whose User-Agent is not in this form.
DISCORD_USER_AGENT = "DiscordBot (raiker, 1.0)"

SLACK_API = "https://slack.com/api"
#: Slack cuts a message off past 40,000 characters; staying under it keeps
#: "refused, never cut short" true.
SLACK_MAX_TEXT_CHARS = 39_000


def _direct_recipient(
    channel_type: str, pairing: dict[str, Any], arguments: dict[str, Any]
) -> str | AdapterRefusal:
    """The owner, or a sender an action names who the owner already allowed."""
    owner = str(pairing.get("owner_sender_id") or "").strip()
    recipient = str(arguments.get("chat_id") or owner).strip()
    if not recipient:
        return AdapterRefusal(
            f"{channel_type}_recipient_missing",
            "Delivery refused: no recipient given and the pairing has no bound owner sender.",
        )
    if recipient != owner:
        try:
            allowed = set(json.loads(pairing.get("sender_allowlist_json") or "[]"))
        except (ValueError, TypeError):
            allowed = set()
        if recipient not in allowed:
            return AdapterRefusal(
                f"{channel_type}_recipient_not_allowlisted",
                "Delivery refused: the recipient is not on this channel's sender allowlist.",
            )
    return recipient


def _direct_only(max_text_chars: int, max_messages: int = 1) -> ChannelCapabilities:
    return {
        "direct_messages": True,
        "group_chats": False,
        "threads": False,
        "streaming": False,
        "media": False,
        "reactions": False,
        "edits_and_deletes": False,
        "buttons": False,
        "typing_indicator": False,
        "max_text_chars": max_text_chars,
        "max_messages": max_messages,
        "authentication": "A bot token, kept encrypted in Raiker or read from this host's environment",
    }


def _units(text: str) -> int:
    """Length as UTF-16 counts it, the stricter of the ways Discord may measure."""
    return len(text.encode("utf-16-le")) // 2


def split_text(text: str, limit: int) -> list[str]:
    """``text`` in order, in parts no longer than ``limit``.

    Broken at a blank line, else a line end, else a space, else anywhere. A code
    block cut in two is closed and opened again, so each part reads correctly.
    """
    parts: list[str] = []
    rest, opened = text, ""
    while rest:
        room = limit - _units(opened) - len("\n```")
        if _units(opened + rest) <= limit:
            parts.append(opened + rest)
            break
        end, used = 0, 0
        while used + (width := 2 if ord(rest[end]) > 0xFFFF else 1) <= room:
            used += width
            end += 1
        for mark in ("\n\n", "\n", " "):
            at = rest.rfind(mark, end // 2, end)
            if at > 0:
                end = at + len(mark)
                break
        piece, rest = rest[:end], rest[end:]
        fence = opened.rstrip("\n")
        for line in piece.splitlines():
            if line.lstrip().startswith("```"):
                fence = "" if fence else line.strip()[:40]
        if (opened + piece).strip():
            parts.append(opened + piece.rstrip() + ("\n```" if fence else ""))
        opened = f"{fence}\n" if fence else ""
        if not fence:
            rest = rest.lstrip("\n")
    return parts or [text]


class DiscordAdapter:
    """One bot, in its direct chats with the senders the owner allowed."""

    channel_type = "discord"
    capabilities: ChannelCapabilities = _direct_only(
        DISCORD_MAX_TEXT_CHARS * DISCORD_MAX_MESSAGES, DISCORD_MAX_MESSAGES
    )
    #: Discord takes five messages in five seconds in one chat.
    seconds_between_messages = 1.1

    @staticmethod
    def split(text: str) -> list[str]:
        return split_text(text, DISCORD_MAX_TEXT_CHARS)

    @staticmethod
    def headers(token: str) -> dict[str, str]:
        return {"Authorization": f"Bot {token}", "User-Agent": DISCORD_USER_AGENT}

    def address_request(
        self, *, pairing: dict[str, Any], arguments: dict[str, Any], token: str | None
    ) -> OutboundRequest | AdapterRefusal:
        """Discord sends to a chat, not a person: ask which chat is theirs."""
        token = token or channel_token(None, "discord")
        if not token:
            return AdapterRefusal(
                "discord_bot_token_missing",
                "Discord delivery refused: no bot token is saved in Messaging or set as "
                "RAIKER_DISCORD_BOT_TOKEN.",
            )
        recipient = _direct_recipient("discord", pairing, arguments)
        if isinstance(recipient, AdapterRefusal):
            return recipient
        return OutboundRequest(
            url=f"{DISCORD_API}/users/@me/channels",
            body=json.dumps({"recipient_id": recipient}).encode("utf-8"),
            headers=self.headers(token),
        )

    def address(self, response_body: bytes) -> str | None:
        """The chat's id. Digits only: it becomes part of the next URL's path."""
        value = str(_json_object(response_body).get("id") or "")
        return value if value.isdigit() and len(value) <= 24 else None

    def outbound(
        self, *, connector_id: str, pairing: dict[str, Any], arguments: dict[str, Any],
        text: str, delivered_at: str, delivery_id: str, token: str | None = None,
    ) -> OutboundRequest | AdapterRefusal:
        token = token or channel_token(None, "discord")
        chat = str(arguments.get("channel_address") or "")
        if not token or not chat.isdigit():
            return AdapterRefusal("discord_send_failed", "Discord delivery refused: no chat was opened.")
        return OutboundRequest(
            url=f"{DISCORD_API}/channels/{chat}/messages",
            # No mention in a model's words may notify anyone.
            body=json.dumps(
                {"content": text, "allowed_mentions": {"parse": []}}, sort_keys=True
            ).encode("utf-8"),
            headers=self.headers(token),
        )

    def provider_message_id(self, response_body: bytes) -> str | None:
        return _clean_provider_id(_json_object(response_body).get("id"))

    def parse_inbound(self, payload: dict[str, Any]) -> InboundMessage | None:
        """One message object from the direct chat."""
        author = payload.get("author")
        text = payload.get("content")
        if not isinstance(author, dict) or not isinstance(text, str) or not text.strip():
            return None
        sender = str(author.get("id") or "")
        if not sender:
            return None
        name = author.get("global_name") or author.get("username")
        return InboundMessage(
            sender_id=sender,
            text=text,
            conversation_scope="direct",
            from_bot=bool(author.get("bot") or author.get("system")),
            event_id=f"discord:{payload.get('channel_id')}:{payload.get('id')}",
            sender_label=name.strip()[:80] if isinstance(name, str) and name.strip() else None,
        )


class SlackAdapter:
    """One Slack app's bot, in its direct chats with the senders the owner allowed."""

    channel_type = "slack"
    capabilities: ChannelCapabilities = _direct_only(SLACK_MAX_TEXT_CHARS)

    def outbound(
        self, *, connector_id: str, pairing: dict[str, Any], arguments: dict[str, Any],
        text: str, delivered_at: str, delivery_id: str, token: str | None = None,
    ) -> OutboundRequest | AdapterRefusal:
        token = token or channel_token(None, "slack")
        if not token:
            return AdapterRefusal(
                "slack_bot_token_missing",
                "Slack delivery refused: no bot token is saved in Messaging or set as "
                "RAIKER_SLACK_BOT_TOKEN.",
            )
        recipient = _direct_recipient("slack", pairing, arguments)
        if isinstance(recipient, AdapterRefusal):
            return recipient
        # `<!channel>` and `<@U…>` in a model's words would notify people; Slack
        # reads them only between angle brackets, which it asks callers to escape.
        safe = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        return OutboundRequest(
            url=f"{SLACK_API}/chat.postMessage",
            body=json.dumps(
                {"channel": recipient, "text": safe, "unfurl_links": False}, sort_keys=True
            ).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json; charset=utf-8",
            },
        )

    def delivery_error(self, response_body: bytes) -> str | None:
        """Slack answers HTTP 200 with ``{"ok": false, "error": …}`` for a refusal."""
        parsed = _json_object(response_body)
        if parsed.get("ok") is True:
            return None
        return slack_reason(parsed.get("error"))

    def provider_message_id(self, response_body: bytes) -> str | None:
        return _clean_provider_id(_json_object(response_body).get("ts"))

    def parse_inbound(self, payload: dict[str, Any]) -> InboundMessage | None:
        sender, text = payload.get("user"), payload.get("text")
        if not isinstance(sender, str) or not sender or not isinstance(text, str) or not text.strip():
            return None
        return InboundMessage(
            sender_id=sender,
            text=text.replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&"),
            conversation_scope="direct",
            from_bot=bool(payload.get("bot_id") or payload.get("subtype")),
            event_id=f"slack:{payload.get('channel')}:{payload.get('ts')}",
        )


def slack_reason(error: object) -> str:
    """Slack's error word as one of a few reasons the owner can act on."""
    code = str(error or "")
    if code in {"invalid_auth", "not_authed", "account_inactive", "token_revoked", "token_expired"}:
        return "slack_token_refused"
    if code in {"missing_scope", "not_allowed_token_type"}:
        return "slack_scope_missing"
    if code in {"ratelimited", "rate_limited"}:
        return "slack_rate_limited"
    if code in {"user_not_found", "channel_not_found", "users_not_found", "cannot_dm_bot"}:
        return "slack_recipient_unknown"
    return "slack_send_failed"


#: Channel types whose replies go to a person's own chat (the pairing's owner
#: sender) rather than to a URL the owner binds.
OWNER_CHAT_CHANNEL_TYPES = frozenset({"telegram", "signal", "discord", "slack"})


_ADAPTERS: dict[str, ChannelAdapter] = {
    a.channel_type: a for a in (
        TelegramAdapter(), WebhookAdapter(), SignalAdapter(), DiscordAdapter(), SlackAdapter(),
    )
}


def adapter_for(channel_type: str) -> ChannelAdapter | None:
    """The adapter for a channel type, or ``None`` if this build has no wire
    format for it — which is a refusal with a name, not a hopeful attempt."""
    return _ADAPTERS.get(channel_type)


def channel_capabilities(channel_type: str) -> ChannelCapabilities | None:
    """What a channel type can carry, or ``None`` when this build has no adapter for it."""
    adapter = _ADAPTERS.get(channel_type)
    return dict(adapter.capabilities) if adapter is not None else None  # type: ignore[return-value]


def adapter_channel_types() -> tuple[str, ...]:
    return tuple(sorted(_ADAPTERS))
