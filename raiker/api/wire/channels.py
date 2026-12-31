# SPDX-License-Identifier: Apache-2.0
"""Pairing and routing a channel, and what the inbound receivers answer."""

from __future__ import annotations

from typing import Literal, NotRequired

from typing_extensions import TypedDict

from raiker.control.views.extensions import ChannelRoutingMode


class ChannelPaired(TypedDict):
    """Paired is not enabled: that is a second decision."""

    ok: bool
    pairing_id: str
    enabled: bool


class ChannelEnabledSet(TypedDict):
    ok: bool
    pairing_id: str
    enabled: bool
    #: §13.2 item 6 — the pairing's revision after this change.
    revision: NotRequired[str]


class ChannelPausedSet(TypedDict):
    """DEC-14 step 10 — paused keeps receiving and recording; it starts and sends nothing."""

    ok: bool
    pairing_id: str
    paused: bool
    revision: NotRequired[str]


class ChannelSendersSet(TypedDict):
    ok: bool
    pairing_id: str
    sender_count: int
    revision: NotRequired[str]


class ChannelRoutingSet(TypedDict):
    ok: bool
    pairing_id: str
    routing_mode: ChannelRoutingMode
    revision: NotRequired[str]


class ChannelUnpaired(TypedDict):
    ok: bool
    pairing_id: str
    removed: bool


class ChannelDeliveryReviewed(TypedDict):
    """DEC-14 step 7 — a failed or unknown delivery is off the review list."""

    ok: bool
    receipt_id: str
    reviewed_at: str


class ChannelFailedMessageSettled(TypedDict):
    """A message Raiker had kept because it could not handle it is off the list."""

    ok: bool
    failed_id: str
    outcome: Literal["retried", "discarded"]


class ChannelReplySent(TypedDict):
    """BUG-315 — a held reply the owner sent: whether it went, never its text."""

    ok: bool
    receipt_id: str
    held: bool
    delivered: bool
    connector_id: NotRequired[str]
    channel_type: NotRequired[str]
    sent_bytes: NotRequired[int]
    #: How many messages the reply was sent as.
    messages: NotRequired[int]
    status: NotRequired[int]
    signed: NotRequired[bool]
    provider_message_id: NotRequired[str | None]


class ChannelTestDelivered(TypedDict):
    """One governed test delivery: sizes and status, never the text sent."""

    ok: bool
    delivered: bool
    connector_id: str
    channel_type: str
    sent_bytes: int
    #: How many messages the text was sent as.
    messages: int
    status: int
    signed: bool
    #: DEC-14 step 7 — the platform's own id for the message, when its answer
    #: carried one.
    provider_message_id: NotRequired[str | None]


class ChannelSenderRouteView(TypedDict):
    sender_id: str
    project_id: str
    session_id: str | None


class ChannelSenderRoutesSet(TypedDict):
    ok: bool
    pairing_id: str
    routes: list[ChannelSenderRouteView]
    revision: str


class ChannelPersonaSet(TypedDict):
    ok: bool
    pairing_id: str
    persona_id: str | None
    revision: str


class ChannelToolsetSet(TypedDict):
    ok: bool
    pairing_id: str
    toolset_id: str | None
    revision: str


class ChannelRoutePreview(TypedDict):
    """06 §3 — where a message from one sender would land, and why."""

    rule: Literal["sender", "pairing"]
    sender_id: str
    project_id: str | None
    session_id: str | None
    revision: str
    reason_code: str | None


class InboundRoute(TypedDict):
    """What the stored route did with an inbound message; message fields grant nothing."""

    routed: bool
    routing_mode: str
    reason_code: NotRequired[str]
    action: NotRequired[Literal["stop", "steer"]]
    session_id: NotRequired[str]
    turn_id: NotRequired[str]
    status: NotRequired[str]
    reply: NotRequired[str]
    #: BUG-315 — what became of the answer on Telegram: sent back to the
    #: owner's chat, held for the owner because it carries sensitive
    #: information, or refused (the receipt says why).
    reply_delivery: NotRequired[Literal["delivered", "held", "failed"]]
    #: 06 §3 — the rule that chose where it landed, and the revision it was read from.
    route_rule: NotRequired[ChannelRoutePreview]


class ChannelInboundAccepted(InboundRoute):
    """An inbound message recorded; quarantined unless the route carried it somewhere."""

    ok: bool
    channel_message_id: str
    trust_level: Literal["owner", "untrusted"]
    quarantined: bool


class ChannelDestinationSet(TypedDict):
    """A webhook channel's destination bound or cleared — whether, never where."""

    ok: bool
    pairing_id: str
    has_destination: bool
    revision: NotRequired[str]


class ChannelSecretChanged(TypedDict):
    """A channel token saved or removed — its name and where one now comes from."""

    ok: bool
    connector_id: str
    name: str
    source: Literal["environment", "raiker"] | None


class SignalSetup(TypedDict):
    """How far the owner is with linking Signal, and the code to scan while there is one."""

    ok: bool
    installed: bool
    version: str | None
    number: str | None
    source: Literal["environment", "raiker"] | None
    #: ``None`` when the owner runs the daemon, so Raiker cannot say.
    running: bool | None
    #: Numbers signal-cli already holds on this computer.
    found_numbers: list[str]
    link_state: Literal["idle", "starting", "scan", "linked", "failed"]
    link_reason_code: str | None
    #: Each row as the lengths of its dark and light runs in turn, dark first.
    #: A one-time device link: never stored or logged.
    code: list[list[int]] | None


class ChannelUpdateIgnored(TypedDict):
    """A transport update that is not a message: acknowledged so it is not retried."""

    ok: bool
    ignored: str


class ApprovalRelayAnswered(TypedDict):
    ok: bool
    relay_id: str
    approval_id: str
    status: str
    resumable: bool
