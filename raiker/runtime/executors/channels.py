from __future__ import annotations

import hashlib
import hmac
import os
import time
from contextlib import suppress
from pathlib import Path
from typing import TYPE_CHECKING

from raiker.channels.adapters import AdapterRefusal, ChannelAdapter, adapter_for
from raiker.channels.secrets import token as channel_token
from raiker.contracts.ids import new_id, utc_now
from raiker.contracts.models import ApprovalRelayRecord
from raiker.runtime.executors.base import ExecutionResult
from raiker.runtime.executors.sandbox import SandboxError, channel_egress_allowlist, post_url
from raiker.storage.sqlite import SQLiteStore

if TYPE_CHECKING:
    from raiker.runtime.authority.models import Principal
    from raiker.runtime.authority.router import GovernedAction

# Reference channel: a single, bounded outbound connector (webhook transport).
# Outbound delivery is constrained by an owner-controlled egress allowlist; the
# relay is metadata-only (it queues a pending approval relay, it never resolves
# an approval). Inbound traffic is handled separately and always labelled
# untrusted (see raiker/api/routes_channels.py). This is the one reference
# transport for Phase 4 slice 4; other transports remain gated/fail-closed.


def sign_delivery(body: bytes) -> tuple[str, bool]:
    """``(signature, signed)`` for one outbound body.

    The webhook connector profile declares transport ``signed_http_callback`` and
    auth ``signed_message_reference``. Until this existed, the executor POSTed an
    unsigned body — so a receiver had no way to tell a Raiker delivery from
    anything else that could reach the URL, and the profile's declaration was
    documentation rather than a fact.

    HMAC-SHA256 over the exact bytes sent, keyed by ``RAIKER_CHANNEL_OUTBOUND_SECRET``.
    The secret is read at delivery and never stored, logged or returned.

    **Unset means unsigned, not refused**, and that is deliberate: the owner
    controls both ends of a webhook they configured, and hard-blocking their own
    destination is prevention-by-restriction. The delivery says so in its summary
    and its artifacts, so an unsigned delivery is a visible state rather than a
    silent one, and a receiver that requires a signature simply rejects it.
    """
    secret = os.environ.get("RAIKER_CHANNEL_OUTBOUND_SECRET", "").strip()
    if not secret:
        return "", False
    digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return f"sha256={digest}", True


def _enabled_pairing(store: SQLiteStore, connector_id: str) -> dict | None:
    for pairing in store.list_channel_pairings(enabled_only=True):
        if pairing.get("connector_id") == connector_id:
            return pairing
    return None


#: UX-MSG-03 — the authority the control service stamps on the owner's own test
#: delivery. The setup checklist puts *test* before *turn on*, and a test that
#: needed the channel switched on could only ever be run after the step it was
#: meant to clear. Runtime-authored like every ``authority_kind``: no model
#: argument can set it, and ``external_channel_runtime`` has no model entry path.
OWNER_CHANNEL_TEST = "owner_channel_test"


def _owner_test_pairing(
    store: SQLiteStore, connector_id: str, action: GovernedAction
) -> dict | None:
    """The paired-but-off channel an owner test names, or ``None``.

    Only the pairing itself is relaxed. The capability gate, the decision mode,
    the egress allowlist and the bound destination apply exactly as they do to a
    channel that is on, and an inbound message to an off channel is still
    refused.
    """
    if action.authority_kind != OWNER_CHANNEL_TEST or not action.authority_id:
        return None
    pairing = store.get_channel_pairing(action.authority_id)
    if pairing is None or pairing.get("connector_id") != connector_id:
        return None
    return pairing


class ExternalChannelExecutor:
    """Real executor for ``external_channel_runtime`` — bounded outbound webhook delivery."""

    capability = "external_channel_runtime"

    def __init__(self, workspace_root: str | Path, store: SQLiteStore) -> None:
        self._ws = Path(workspace_root).resolve()
        self._store = store

    def execute(self, action: GovernedAction, principal: Principal) -> ExecutionResult:
        connector_id = str(action.arguments.get("connector_id", "")).strip()
        text = str(action.arguments.get("text", ""))
        if not connector_id:
            return ExecutionResult(
                ok=False, capability=self.capability, action_id=action.action_id,
                reason_code="missing_argument:connector_id_or_url",
                summary="Channel delivery denied: connector_id and url required.",
            )
        pairing = _enabled_pairing(self._store, connector_id)
        if pairing is None:
            pairing = _owner_test_pairing(self._store, connector_id, action)
        if pairing is None:
            return ExecutionResult(
                ok=False, capability=self.capability, action_id=action.action_id,
                reason_code="channel_not_paired_or_disabled",
                summary="Channel delivery denied: connector is not paired/enabled.",
            )

        # DEC-14 step 7 — the delivery's record exists before anything is sent,
        # and says what became of it independently of the task that asked: a
        # refusal, a failure at the destination and a delivery are each a
        # stage on the one receipt. Queued now; settled below on every path.
        receipt = _DeliveryReceipt(self._store, action, connector_id, pairing)

        if bool(pairing.get("paused")):
            # DEC-14 step 10 — a paused channel is contained: nothing is sent
            # to it, a test included, until the owner resumes it.
            return receipt.settle(ExecutionResult(
                ok=False, capability=self.capability, action_id=action.action_id,
                reason_code="channel_paused",
                summary="Channel delivery held: the owner paused this channel.",
            ))
        channel_type = str(pairing.get("channel_type") or "webhooks")
        delivered_at = utc_now()

        # One adapter per channel type, resolved from a table rather than an
        # `if` chain here. What an adapter owns is the wire format and nothing
        # else: the gate, the egress allowlist, the pairing, the sender
        # allowlist and the audit event are all above this line and apply
        # identically whichever one answers.
        adapter = adapter_for(channel_type)
        if adapter is None:
            return receipt.settle(ExecutionResult(
                ok=False, capability=self.capability, action_id=action.action_id,
                reason_code=f"channel_transport_unsupported:{channel_type}",
                summary=f"Channel delivery denied: no wire format for '{channel_type}'.",
            ))
        # DEC-14 step 1 — a reply longer than the channel accepts is refused
        # with the channel's limit, before anything is sent. Cutting it short
        # would deliver a different message than the one approved; sending it
        # would fail at the platform with nothing said about why.
        limit = adapter.capabilities["max_text_chars"]
        most = adapter.capabilities["max_messages"]
        split = getattr(adapter, "split", None)
        parts: list[str] = split(text) if callable(split) and len(text) <= limit else [text]
        if len(text) > limit or len(parts) > most:
            return receipt.settle(ExecutionResult(
                ok=False, capability=self.capability, action_id=action.action_id,
                reason_code="channel_message_too_long",
                summary=(
                    f"Channel delivery refused: the reply is {len(text)} characters and "
                    f"this channel accepts at most {limit}. Shorten it and send again."
                ),
                artifacts={"text_chars": len(text), "max_text_chars": limit},
            ))
        token = channel_token(self._store, channel_type)
        allowlist = channel_egress_allowlist(self._store)
        arguments = dict(action.arguments)
        arguments.pop("channel_address", None)
        # Discord sends to a chat rather than a person, so its adapter first asks
        # which chat is the recipient's. The question goes through the same
        # allowlisted transport, and its answer replaces anything an action
        # claimed the address was.
        address_request = getattr(adapter, "address_request", None)
        if callable(address_request):
            asked = address_request(pairing=pairing, arguments=arguments, token=token)
            if isinstance(asked, AdapterRefusal):
                return receipt.settle(ExecutionResult(
                    ok=False, capability=self.capability, action_id=action.action_id,
                    reason_code=asked.reason_code, summary=asked.summary,
                ))
            try:
                opened = post_url(
                    asked.url, asked.body, egress_allowlist=allowlist, headers=asked.headers,
                    keep_body=True,
                )
            except SandboxError as exc:
                return receipt.settle(ExecutionResult(
                    ok=False, capability=self.capability, action_id=action.action_id,
                    reason_code=str(exc),
                    summary="Channel delivery blocked (egress/transport).",
                ))
            arguments["channel_address"] = adapter.address(opened.pop("body", b""))  # type: ignore[attr-defined]
        sent, sent_bytes = 0, 0
        for part in parts:
            if sent:
                time.sleep(getattr(adapter, "seconds_between_messages", 0.0))
            outcome = self._send_part(
                action, adapter, connector_id=connector_id, channel_type=channel_type,
                pairing=pairing, arguments=arguments, text=part, delivered_at=delivered_at,
                token=token, allowlist=allowlist,
            )
            if not outcome.ok:
                if sent:
                    # The start of the reply has arrived. Calling this only a
                    # failure would invite a resend that repeats it.
                    outcome = ExecutionResult(
                        ok=False, capability=self.capability, action_id=action.action_id,
                        reason_code="channel_partly_delivered",
                        summary=f"Channel delivery stopped after {sent} of {len(parts)} messages: "
                        f"{outcome.reason_code}.",
                        artifacts={"connector_id": connector_id, "channel_type": channel_type,
                                   "messages_sent": sent, "messages": len(parts),
                                   "cause": outcome.reason_code},
                    )
                return receipt.settle(outcome)
            sent += 1
            sent_bytes += int((outcome.artifacts or {}).get("sent_bytes") or 0)
        artifacts = {**(outcome.artifacts or {}), "sent_bytes": sent_bytes, "messages": sent}
        provider_id = artifacts.get("provider_message_id")
        return receipt.settle(ExecutionResult(
            ok=True, capability=self.capability, action_id=action.action_id,
            summary=(
                f"Delivered to '{connector_id}' ({sent_bytes}b"
                + (f", {sent} messages)" if sent > 1 else ")")
                # The adapter already said whether Raiker signs this transport;
                # asking it beats naming a platform here.
                + (", signed." if artifacts.get("signed") else ".")
            ),
            artifacts=artifacts,
        ), provider_message_id=str(provider_id) if provider_id else None)

    def _send_part(
        self, action: GovernedAction, adapter: ChannelAdapter, *, connector_id: str,
        channel_type: str, pairing: dict, arguments: dict, text: str, delivered_at: str,
        token: str, allowlist: frozenset[str],
    ) -> ExecutionResult:
        """One message of the reply: built, sent and read, with nothing recorded."""
        built = adapter.outbound(
            connector_id=connector_id,
            pairing=pairing,
            arguments=arguments,
            text=text,
            delivered_at=delivered_at,
            delivery_id=action.action_id,
            token=token,
        )
        if isinstance(built, AdapterRefusal):
            return ExecutionResult(
                ok=False, capability=self.capability, action_id=action.action_id,
                reason_code=built.reason_code, summary=built.summary,
            )
        url, body, headers, signed = built.url, built.body, built.headers, built.signed

        try:
            result = post_url(
                url, body, egress_allowlist=allowlist, headers=headers,
                keep_body=True,
            )
        except SandboxError as exc:
            return ExecutionResult(
                ok=False, capability=self.capability, action_id=action.action_id,
                reason_code=str(exc),
                summary="Channel delivery blocked (egress/transport).",
            )
        response_body = result.pop("body", b"")
        # A bridge that answers HTTP 200 for a send it did not make (Signal's
        # JSON-RPC daemon) says so in the body. Reading it is the adapter's job;
        # the receipt records the failure instead of a delivery that never was.
        delivery_error = getattr(adapter, "delivery_error", None)
        failed = delivery_error(response_body) if callable(delivery_error) else None
        if failed:
            return ExecutionResult(
                ok=False, capability=self.capability, action_id=action.action_id,
                reason_code=failed,
                summary=f"Channel delivery failed at '{connector_id}': {failed.replace('_', ' ')}.",
                artifacts={"connector_id": connector_id, "channel_type": channel_type,
                           "status": result["status"]},
            )
        # DEC-14 step 7 — the platform's id for what it accepted, and nothing
        # else of its answer: the response body is dropped here.
        provider_id = adapter.provider_message_id(response_body)
        return ExecutionResult(
            ok=True, capability=self.capability, action_id=action.action_id,
            summary="Sent.",
            # Metadata only — never the message text, the target URL, or the
            # signature itself. For Telegram the URL matters twice over: it
            # carries the bot token.
            artifacts={
                "connector_id": connector_id,
                "channel_type": channel_type,
                "sent_bytes": result["sent_bytes"],
                "status": result["status"],
                "signed": signed,
                "provider_message_id": provider_id,
            },
        )


class _DeliveryReceipt:
    """DEC-14 step 7 — one outbound delivery's receipt, written before it is sent.

    The receipt id is the governed action's id, so the record, the audit event
    and the approval it went through name the same delivery. An owner's test is
    a ``test_delivery``; anything else is a ``message``. Holding no text, no
    destination and no provider token — roles, stages and a reason, as every
    channel receipt does (UX-MSG-06).
    """

    def __init__(
        self, store: SQLiteStore, action: GovernedAction, connector_id: str, pairing: dict
    ) -> None:
        self._store = store
        self._id = action.action_id
        if store.load_channel_receipt(action.action_id) is not None:
            # BUG-315 — a held reply the owner chose to send is delivered under
            # the receipt it was held on, so the review list's row and the
            # delivery are one record rather than two.
            store.advance_channel_receipt(action.action_id, stages={"queued_at": utc_now()})
            self._written = True
            return
        try:
            store.insert_channel_receipt(
                receipt_id=action.action_id,
                connector_id=connector_id,
                pairing_id=str(pairing.get("pairing_id") or "") or None,
                direction="outbound",
                kind="test_delivery" if action.authority_kind == OWNER_CHANNEL_TEST else "message",
                stages={"queued_at": utc_now()},
            )
            self._written = True
        except Exception:  # noqa: BLE001 — a missing ledger row never stops a governed send
            self._written = False

    def settle(
        self, result: ExecutionResult, *, provider_message_id: str | None = None
    ) -> ExecutionResult:
        if self._written:
            stage = "delivered_at" if result.ok else "failed_at"
            with suppress(Exception):
                self._store.advance_channel_receipt(
                    self._id,
                    stages={stage: utc_now()},
                    reason_code=None if result.ok else result.reason_code,
                    provider_message_id=provider_message_id,
                )
        return result


class ChannelApprovalRelayExecutor:
    """Real executor for ``channel_approval_relay`` — metadata-only pending relay.

    Records a *pending* approval relay for a paired channel. It never resolves
    an approval (resolution stays metadata-only / owner-only), matching Raiker's
    "approval resolution is metadata-only" posture.
    """

    capability = "channel_approval_relay"

    def __init__(self, workspace_root: str | Path, store: SQLiteStore) -> None:
        self._ws = Path(workspace_root).resolve()
        self._store = store

    def execute(self, action: GovernedAction, principal: Principal) -> ExecutionResult:
        connector_id = str(action.arguments.get("connector_id", "")).strip()
        relayed_action_id = str(action.arguments.get("relayed_action_id", "")).strip()
        if not connector_id or not relayed_action_id:
            return ExecutionResult(
                ok=False, capability=self.capability, action_id=action.action_id,
                reason_code="missing_argument:connector_id_or_relayed_action_id",
                summary="Approval relay denied: connector_id and relayed_action_id required.",
            )
        pairing = _enabled_pairing(self._store, connector_id)
        if pairing is None:
            return ExecutionResult(
                ok=False, capability=self.capability, action_id=action.action_id,
                reason_code="channel_not_paired_or_disabled",
                summary="Approval relay denied: connector is not paired/enabled.",
            )
        if bool(pairing.get("paused")):
            return ExecutionResult(
                ok=False, capability=self.capability, action_id=action.action_id,
                reason_code="channel_paused",
                summary="Approval relay held: the owner paused this channel.",
            )
        if not bool(pairing.get("approval_relay_enabled")) or not str(
            pairing.get("owner_sender_id") or ""
        ):
            return ExecutionResult(
                ok=False,
                capability=self.capability,
                action_id=action.action_id,
                reason_code="channel_approval_relay_not_enabled",
                summary="Approval relay denied: bind the owner sender and enable relay first.",
            )
        relay = ApprovalRelayRecord(
            relay_id=new_id("chr_"),
            pairing_id=str(pairing["pairing_id"]),
            action_id=relayed_action_id,
            status="pending",
            requested_at=utc_now(),
            resolved_at=None,
            resolved_by=None,
        )
        self._store.insert_approval_relay(relay)
        return ExecutionResult(
            ok=True, capability=self.capability, action_id=action.action_id,
            summary="Approval relay queued (pending). Resolution remains metadata-only/owner-only.",
            artifacts={"relay_id": relay.relay_id, "connector_id": connector_id, "status": "pending"},
        )
