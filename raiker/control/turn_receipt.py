# SPDX-License-Identifier: Apache-2.0
"""QUI-F16 — a turn's receipt, from the records the runtime already wrote.

One line at the end of a task: which model answered and roughly what it cost,
what was read, what was changed or sent and when it was approved, and what
left this computer. Every field is read from the turn's own audit events; none
is assembled from what the model said it did. A change or send that did not
succeed is not on the receipt, because it did not happen. A file read that
failed or was refused is, under its own heading: an answer written without the file it asked
for has to say so.

Time is split by stage, so a slow model and a repeated failing read do not look
alike. A stage the provider timed itself says so; the rest is measured here.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import datetime
from typing import Any

from raiker.models.tool_registry import (
    READ_SHAPED_TOOL_NAMES,
    TOOL_FAMILY_BY_TOOL,
    TOOL_LABEL_BY_TOOL,
)

#: What a successful read is counted as, by tool family.
_READ_NOUNS: dict[str, str] = {
    "file-read": "file",
    "web": "web page",
    "connector": "message",
    "memory": "memory",
    # The client appends "read" (`3 files read`); the noun alone, or a
    # repository check read "1 repository read read" (found 2026-11-16).
    "repository": "repository check",
}

#: Read-shaped tools that are bookkeeping rather than reading the owner's things.
#: `help_read` (TOOL-46) reads the help this install ships, not the owner's files.
_NOT_COUNTED: frozenset[str] = frozenset({"tool_search", "update_plan", "skill_load", "help_read"})

#: Families whose successful calls reach a service off this computer.
_SERVICE_BY_FAMILY: dict[str, str] = {"web": "the web"}

#: Tools whose successful calls reach a named service.
_SERVICE_BY_TOOL: dict[str, str] = {
    "outlook_read": "Outlook",
    "outlook_write": "Outlook",
    "github_read": "GitHub",
    "github_write": "GitHub",
    "browser": "the web",
    "browser_act": "the web",
    "git_push": "the Git remote",
    "git_fetch": "the Git remote",
    "git_clone": "the Git remote",
    "cloud_execute": "the cloud runner",
    "remote_execute": "the remote runner",
}


def _payload(event: Mapping[str, Any]) -> Mapping[str, Any]:
    value = event.get("payload")
    return value if isinstance(value, Mapping) else {}


def _ms(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def _between(start: str, end: str) -> int:
    try:
        elapsed = datetime.fromisoformat(end.replace("Z", "+00:00")) - datetime.fromisoformat(start.replace("Z", "+00:00"))
    except ValueError:
        return 0
    return max(0, int(elapsed.total_seconds() * 1000))


class _Stages:
    """Milliseconds by stage, and whether the provider or Raiker timed them."""

    ORDER = ("model_load", "prompt", "waiting", "file_read", "tools", "writing")

    def __init__(self) -> None:
        self.ms: dict[str, int] = {}
        self.reported: dict[str, bool] = {}

    def add(self, stage: str, ms: int | None, *, reported: bool) -> None:
        if ms is None:
            return
        self.ms[stage] = self.ms.get(stage, 0) + ms
        self.reported[stage] = self.reported.get(stage, True) and reported

    def request(self, payload: Mapping[str, Any]) -> None:
        load, prompt = _ms(payload.get("model_load_ms")), _ms(payload.get("prompt_ms"))
        self.add("model_load", load, reported=True)
        self.add("prompt", prompt, reported=True)
        first = _ms(payload.get("first_output_ms"))
        if first is not None:
            # What the wait for the first word was not explained by. With no
            # provider timings, that is the whole wait.
            self.add("waiting", max(0, first - (load or 0) - (prompt or 0)), reported=False)
        self.add("writing", _ms(payload.get("generation_ms")), reported=False)

    def rows(self) -> list[dict[str, Any]]:
        return [
            {"stage": stage, "ms": self.ms[stage], "reported": self.reported[stage]}
            for stage in self.ORDER
            if self.ms.get(stage)
        ]


def _failure(payload: Mapping[str, Any]) -> str:
    for source in (payload.get("error"), (payload.get("output") or {}).get("error") if isinstance(payload.get("output"), Mapping) else None):
        if isinstance(source, Mapping) and source.get("type"):
            return str(source["type"])
    return "failed"


def build_turn_receipt(
    turn_id: str,
    events: Iterable[Mapping[str, Any]],
    *,
    local_providers: frozenset[str],
) -> dict[str, Any]:
    """Everything but the price, which needs the profile (see the caller)."""
    tool_by_action: dict[str, str] = {}
    connector_by_action: dict[str, str] = {}
    approved_at: dict[str, str] = {}
    completed: list[str] = []
    model: str | None = None
    provider: str | None = None
    fallback: dict[str, str] | None = None
    usage = {"input_tokens": 0, "output_tokens": 0, "cache_read_tokens": 0, "cache_write_tokens": 0}
    timed_tokens = 0
    timed_ms = 0
    # Model requests end to end. Waiting for a decision is not in it.
    requests_ms: int | None = None
    stages = _Stages()
    path_by_action: dict[str, str] = {}
    started_at: dict[str, str] = {}
    settled: set[str] = set()
    failed_reads: dict[tuple[str, str], int] = {}
    files: list[str] = []
    toolset: dict[str, Any] | None = None

    for event in events:
        kind = str(event.get("event_type") or "")
        payload = _payload(event)
        if kind == "model_fallback_engaged":
            # MD-5 — a turn answered by a fallback says which candidate it
            # replaced and why, so it is never read as the owner's first choice.
            after = str(payload.get("after_provider") or "")
            if after:
                fallback = {"after_provider": after, "reason": str(payload.get("after_reason") or "")}
        elif kind == "toolset_applied":
            toolset = {"name": str(payload.get("name") or ""), "problem": payload.get("problem") or None}
        elif kind == "model_request_started":
            model = str(payload.get("model") or "") or model
            provider = str(payload.get("provider") or "") or provider
        elif kind == "model_request_stopped":
            if (stopped_ms := _ms(payload.get("elapsed_ms"))) is not None:
                requests_ms = (requests_ms or 0) + stopped_ms
        elif kind == "model_request_completed":
            stages.request(payload)
            took = _ms(payload.get("elapsed_ms"))
            if took is None and (first := _ms(payload.get("first_output_ms"))) is not None:
                # A turn recorded before the whole request was timed.
                took = first + (_ms(payload.get("generation_ms")) or 0)
            if took is not None:
                requests_ms = (requests_ms or 0) + took
            counts = payload.get("usage")
            if isinstance(counts, Mapping):
                for key in usage:
                    value = counts.get(key)
                    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
                        usage[key] += value
                # Speed counts only requests that were streamed and timed, and
                # only their own output tokens, so one untimed request cannot
                # inflate or dilute it.
                generated = counts.get("output_tokens")
                elapsed = payload.get("generation_ms")
                if (
                    isinstance(generated, int) and not isinstance(generated, bool) and generated > 0
                    and isinstance(elapsed, int) and not isinstance(elapsed, bool) and elapsed > 0
                ):
                    timed_tokens += generated
                    timed_ms += elapsed
        elif kind == "action_proposed":
            action = payload.get("action")
            if isinstance(action, Mapping):
                action_id = str(action.get("action_id") or "")
                tool_by_action[action_id] = str(action.get("tool_name") or "")
                arguments = action.get("arguments")
                if isinstance(arguments, Mapping) and arguments.get("connector"):
                    connector_by_action[action_id] = str(arguments.get("connector"))
                if isinstance(arguments, Mapping) and arguments.get("path"):
                    path_by_action[action_id] = str(arguments.get("path"))
        elif kind == "model_tool_call_refused":
            # A refusal names the tool, not the call: it settles the last one proposed.
            tool = str(payload.get("tool_name") or "")
            refused = next(
                (key for key in reversed(tool_by_action) if tool_by_action[key] == tool and key not in settled), ""
            )
            if refused and TOOL_FAMILY_BY_TOOL.get(tool, "") == "file-read":
                settled.add(refused)
                refused_read = (path_by_action.get(refused, ""), "denied")
                failed_reads[refused_read] = failed_reads.get(refused_read, 0) + 1
        elif kind == "tool_started":
            started_at.setdefault(str(payload.get("action_id") or ""), str(event.get("timestamp") or ""))
        elif kind == "approval_received":
            action_id = str(payload.get("action_id") or "")
            if action_id:
                approved_at[action_id] = str(event.get("timestamp") or "")
        elif kind in ("tool_completed", "tool_failed", "approval_executed"):
            output = payload.get("output")
            status = payload.get("status") or (output.get("status") if isinstance(output, Mapping) else None)
            action_id = str(payload.get("action_id") or "")
            tool = tool_by_action.get(action_id, "")
            reading = TOOL_FAMILY_BY_TOOL.get(tool, "") == "file-read"
            if action_id and action_id not in settled:
                settled.add(action_id)
                begun = started_at.get(action_id)
                if begun:
                    stages.add(
                        "file_read" if reading else "tools",
                        _between(begun, str(event.get("timestamp") or "")), reported=False,
                    )
                if reading and status in ("failed", "denied"):
                    failed_read = (path_by_action.get(action_id, ""), "denied" if status == "denied" else _failure(payload))
                    failed_reads[failed_read] = failed_reads.get(failed_read, 0) + 1
                elif tool == "read_file" and isinstance(output, Mapping) and output.get("path"):
                    # The path Raiker opened, not the one the model asked for.
                    if (opened := str(output["path"])) not in files:
                        files.append(opened)
            if kind != "tool_failed" and action_id and status in ("success", "executed", "completed") and action_id not in completed:
                completed.append(action_id)

    reads: dict[str, int] = {}
    changes: list[dict[str, Any]] = []
    services: list[str] = []
    for action_id in completed:
        tool = tool_by_action.get(action_id, "")
        if not tool or tool in _NOT_COUNTED:
            continue
        family = TOOL_FAMILY_BY_TOOL.get(tool, "")
        service = _SERVICE_BY_TOOL.get(tool) or _SERVICE_BY_FAMILY.get(family)
        if tool.startswith("connector_") and action_id in connector_by_action:
            service = connector_by_action[action_id].replace("_", " ").title()
        if service and service not in services:
            services.append(service)
        if tool in READ_SHAPED_TOOL_NAMES and family in _READ_NOUNS:
            noun = _READ_NOUNS[family]
            reads[noun] = reads.get(noun, 0) + 1
        elif tool not in READ_SHAPED_TOOL_NAMES:
            changes.append({
                "label": TOOL_LABEL_BY_TOOL.get(tool, tool.replace("_", " ")),
                "approved_at": approved_at.get(action_id),
            })

    local = provider in local_providers if provider else False
    # BUG-340 — a local runtime's cloud model runs off the device.
    if local and model and model.strip().lower().endswith(("-cloud", ":cloud")):
        local = False
    return {
        "turn_id": turn_id,
        "model": model,
        "provider": provider,
        "local": local,
        "fallback": fallback,
        "reads": reads,
        "changes": changes,
        "left_computer": services,
        "output_tokens": usage["output_tokens"],
        # Too short a window says nothing about speed; a quarter second is the floor.
        "tokens_per_second": round(timed_tokens * 1000 / timed_ms, 1) if timed_ms >= 250 else None,
        # The time Raiker worked: model requests and tools. ``None`` when no request was timed.
        "duration_ms": None if requests_ms is None else requests_ms + stages.ms.get("file_read", 0) + stages.ms.get("tools", 0),
        "stages": stages.rows(),
        "files": files,
        "failed_reads": [
            {"path": path, "reason": reason, "times": times, "suggestions": []}
            for (path, reason), times in failed_reads.items()
        ],
        "toolset": toolset,
        "_usage": usage,
        "_timed": (timed_tokens, timed_ms),
    }
