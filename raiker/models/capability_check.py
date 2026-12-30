"""What this exact model can do for Build, proved rather than assumed.

Four facts are kept apart, because each one says something the others do not:

* **reachable**: the server answered at all;
* **chat**: the model wrote a reply;
* **direct read**: given a file Raiker read for it, the model used the content;
* **native tools**: the model itself asked for ``read_file``, Raiker ran that
  call, and the model used what came back.

A direct read never certifies tool calling: there Raiker chose the file and the
model chose nothing. So the two are separate requests with separate values.

The evidence is a random value in a file in a temporary folder, made for the
test and deleted after it. A model cannot guess the value, so repeating it means
the content arrived. The file is read by the same function a turn uses, and no
project, repository or tool of the owner's is involved.

A result belongs to one ``(profile, model)`` and is what was seen then. It
grants nothing and blocks nothing: a model that fails stays usable for Chat.
"""

from __future__ import annotations

import json
import secrets
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from raiker.contracts.ids import utc_now
from raiker.models.contracts import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    ToolCallProposal,
    ToolSpec,
)
from raiker.models.exceptions import (
    ModelProviderError,
    ProviderUnsupportedCapabilityError,
    provider_error_code,
)
from raiker.models.server_check import advice

CHECK_FILE = "raiker-check.txt"
READ_FILE = ToolSpec(
    "read_file",
    "Read one text file and return its content.",
    {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]},
)
_ASK = f"Read the file {CHECK_FILE} and reply with only the value it contains."
#: Enough for a short thinking model to reach its answer, small enough to stay cheap.
MAX_TOKENS = 1024


async def _chat(provider: Any, profile_id: str, messages: list[ModelMessage], tools: list[ToolSpec]) -> ModelResponse:
    response = await provider.chat(
        ModelRequest(
            profile_id, provider.provider, provider.model, messages, tools or None,
            max_tokens=MAX_TOKENS, stream=False,
        )
    )
    assert isinstance(response, ModelResponse)
    return response


def _read(root: Path, arguments: Mapping[str, Any]) -> dict[str, Any]:
    from raiker.tools.filesystem import FilesystemSafetyError, read_file

    try:
        return read_file(root, str(arguments.get("path") or ""))
    except FilesystemSafetyError as exc:
        return {"status": "failed", "error": {"type": str(exc)}}


def _exchange(call: ToolCallProposal, result: Mapping[str, Any]) -> list[ModelMessage]:
    return [
        ModelMessage("system", "Answer from the tool result."),
        ModelMessage("user", _ASK),
        ModelMessage("assistant", "", tool_calls=(call,)),
        ModelMessage("tool", json.dumps(dict(result)), name=call.tool_name, tool_call_id=call.call_id),
    ]


async def _direct_read(provider: Any, profile_id: str, root: Path) -> tuple[bool, str]:
    value = f"read-{secrets.token_hex(4)}"
    (root / CHECK_FILE).write_text(value, encoding="utf-8")
    call = ToolCallProposal("raiker_check_read", READ_FILE.name, {"path": CHECK_FILE})
    result = _read(root, call.arguments)
    answer = await _chat(provider, profile_id, _exchange(call, result), [])
    if value in answer.text:
        return True, f"Raiker read {CHECK_FILE} and the model returned its value."
    return False, f"Raiker read {CHECK_FILE}, but the model did not return its value."


async def _native_tools(provider: Any, profile_id: str, root: Path) -> tuple[str, str]:
    value = f"tool-{secrets.token_hex(4)}"
    (root / CHECK_FILE).write_text(value, encoding="utf-8")
    try:
        first = await _chat(
            provider, profile_id,
            [
                ModelMessage("system", "Use the read_file tool to read files."),
                ModelMessage("user", _ASK),
            ],
            [READ_FILE],
        )
    except ProviderUnsupportedCapabilityError:
        return "refused", "The server refused a request that offered a tool."
    call = next((item for item in first.tool_calls if item.tool_name == READ_FILE.name), None)
    if call is None:
        if READ_FILE.name in first.text:
            return "as_text", "The model wrote its tool call as text."
        return "not_called", "The model answered without calling the tool."
    result = _read(root, call.arguments)
    if result.get("status") != "success":
        reason = str((result.get("error") or {}).get("type") or "failed")
        return "failed", f"The model called read_file, and the read failed ({reason})."
    second = await _chat(provider, profile_id, _exchange(call, result), [READ_FILE])
    if value in second.text:
        return "verified", f"The model called read_file on {CHECK_FILE} and returned its value."
    return "failed", "The model called read_file but did not return what the file said."


async def run(router: Any, provider_token: str, model: str) -> dict[str, Any]:
    """Test one model. Every field is an observation; ``None`` means not reached."""
    profile = router._profile(provider_token, model)  # noqa: SLF001 — the router's own resolution
    provider = router._factory(profile).create(profile)  # noqa: SLF001
    # Native parsing only: Raiker's text-JSON fallback would make a server that
    # returns the call as text look like one that calls tools.
    if hasattr(provider, "tool_call_mode"):
        provider.tool_call_mode = "native"
    seen: dict[str, Any] = {
        "reachable": False, "chat": None, "direct_read": None, "native_tools": None,
        "reason_code": None, "evidence": [], "checked_at": utc_now(),
    }
    evidence: list[str] = seen["evidence"]
    try:
        with tempfile.TemporaryDirectory(prefix="raiker-model-check-") as folder:
            root = Path(folder).resolve()
            reply = await _chat(provider, profile.profile_id, [ModelMessage("user", "Reply with the word ready.")], [])
            seen["reachable"] = True
            seen["chat"] = bool(reply.text.strip())
            evidence.append("The model replied." if seen["chat"] else "The model returned an empty reply.")
            # Only Ollama turns run the owner's explicit read without the model
            # asking for it, so only there is it something a turn can use.
            if profile.provider == "ollama":
                seen["direct_read"], line = await _direct_read(provider, profile.profile_id, root)
                evidence.append(line)
            seen["native_tools"], line = await _native_tools(provider, profile.profile_id, root)
            evidence.append(line)
    except ModelProviderError as exc:
        seen["reason_code"] = provider_error_code(exc)
        evidence.append(
            "The server stopped answering during the test." if seen["reachable"] else "The server did not answer."
        )
    finally:
        await provider.aclose()
    verdict = {"verified": "native"}.get(str(seen["native_tools"]), str(seen["native_tools"]))
    seen["advice"] = advice(profile.provider, verdict, None)
    return seen


def save(store: Any, owner_principal_id: str, profile_id: str, model: str, seen: Mapping[str, Any]) -> None:
    """Keep the result. A failed connection keeps what was proved before it.

    The server being off says nothing about what the model can do, so it is
    recorded beside the last real result instead of replacing it.
    """
    previous = load(store, owner_principal_id, profile_id, model)
    kept = dict(seen)
    if not seen.get("reachable") and previous is not None:
        kept = {
            **previous, "reachable": False, "reason_code": seen.get("reason_code"),
            "checked_at": seen.get("checked_at"),
        }
    elif seen.get("native_tools") is not None:
        kept["verified_at"] = seen.get("checked_at")
    with store.connect() as connection:
        connection.execute(
            """INSERT INTO model_capability_checks (owner_principal_id, profile_id, model, result_json, checked_at)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(owner_principal_id, profile_id, model)
               DO UPDATE SET result_json = excluded.result_json, checked_at = excluded.checked_at""",
            (owner_principal_id, profile_id, model, json.dumps(kept, sort_keys=True), str(seen.get("checked_at") or "")),
        )


def load(store: Any, owner_principal_id: str, profile_id: str, model: str) -> dict[str, Any] | None:
    with store.connect() as connection:
        row = connection.execute(
            "SELECT result_json FROM model_capability_checks "
            "WHERE owner_principal_id = ? AND profile_id = ? AND model = ?",
            (owner_principal_id, profile_id, model),
        ).fetchone()
    if row is None:
        return None
    try:
        value = json.loads(str(row["result_json"]))
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def view(profile_id: str, model: str, seen: Mapping[str, Any] | None) -> dict[str, Any]:
    """The wire shape, for a model that was tested and one that never was."""
    found = seen or {}
    return {
        "profile_id": profile_id,
        "model": model,
        "tested": seen is not None,
        "reachable": found.get("reachable"),
        "chat": found.get("chat"),
        "direct_read": found.get("direct_read"),
        "native_tools": found.get("native_tools"),
        "reason_code": found.get("reason_code"),
        "evidence": [str(line) for line in found.get("evidence") or []],
        "advice": [str(line) for line in found.get("advice") or []],
        "checked_at": found.get("checked_at"),
        "verified_at": found.get("verified_at"),
    }
