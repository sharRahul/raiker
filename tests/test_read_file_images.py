"""read_file reads images and the turn shows them to the model.

An image read is reported in the tool result by type and size only; the turn
loads the bytes and attaches them to a user message after the tool results,
because providers accept images only there. A model that cannot see gets a
note instead, and image bytes never enter the event log.
"""

from __future__ import annotations

import base64
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from raiker.contracts.ids import new_id
from raiker.contracts.models import (
    ClientMetadata,
    PromptEnvelope,
    PromptOptions,
    PromptPayload,
    UserMetadata,
)
from raiker.events.writer import EventLogWriter
from raiker.models.contracts import ModelMessage, ModelResponse, ToolCallProposal, ToolSpec
from raiker.policy.config import StaticPolicyConfig
from raiker.policy.engine import PolicyEngine
from raiker.runtime.orchestrator import RuntimeOrchestrator
from raiker.storage.sqlite import SQLiteStore
from raiker.tools.filesystem import (
    MAX_READ_IMAGE_BYTES,
    image_media_type,
    load_workspace_image,
    read_file,
)
from tests.machine_identity_helpers import IdentityBoundTestBroker as ToolBroker

PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
)


def test_media_type_sniffed_from_bytes() -> None:
    assert image_media_type(PNG_BYTES[:12]) == "image/png"
    assert image_media_type(b"\xff\xd8\xff\xe0" + b"\0" * 8) == "image/jpeg"
    assert image_media_type(b"GIF89a" + b"\0" * 6) == "image/gif"
    assert image_media_type(b"RIFF\0\0\0\0WEBP") == "image/webp"
    assert image_media_type(b"hello world!") is None


def test_read_file_reports_an_image_without_its_bytes(tmp_path: Path) -> None:
    # The extension does not matter: the bytes decide.
    (tmp_path / "shot.dat").write_bytes(PNG_BYTES)
    result = read_file(tmp_path, "shot.dat")
    assert result["status"] == "success"
    assert result["image"] == {"media_type": "image/png", "bytes": len(PNG_BYTES)}
    assert base64.b64encode(PNG_BYTES).decode() not in json.dumps(result)
    assert load_workspace_image(tmp_path, "shot.dat") == ("image/png", PNG_BYTES)


def test_read_file_image_limits(tmp_path: Path) -> None:
    (tmp_path / "a.png").write_bytes(PNG_BYTES)
    assert read_file(tmp_path, "a.png", offset=1)["error"]["type"] == "ranges_not_for_images"
    big = PNG_BYTES + b"\0" * (MAX_READ_IMAGE_BYTES + 1)
    (tmp_path / "big.png").write_bytes(big)
    assert read_file(tmp_path, "big.png")["error"]["type"] == "image_too_large"
    assert load_workspace_image(tmp_path, "big.png") is None


class ReadImageRouter:
    """Asks for read_file on shot.png, then answers; records what it was sent."""

    def __init__(self, *, vision: bool) -> None:
        self.vision = vision
        self.seen: list[Sequence[ModelMessage]] = []

    def supports_vision(self, provider: str, model: str) -> bool:
        return self.vision

    def _reply(self, messages: Sequence[ModelMessage]) -> ModelResponse:
        self.seen.append(list(messages))
        if len(self.seen) == 1:
            return ModelResponse(
                text="",
                tool_calls=[
                    ToolCallProposal(
                        call_id="c1", tool_name="read_file", arguments={"path": "shot.png"}
                    )
                ],
                finish_reason="tool_calls",
            )
        return ModelResponse(text="It is a one-pixel image.", finish_reason="stop")

    async def achat(
        self,
        provider: str,
        model: str,
        messages: Sequence[ModelMessage],
        tools: Sequence[ToolSpec] | None = None,
    ) -> ModelResponse:
        return self._reply(messages)

    def chat(
        self,
        provider: str,
        model: str,
        messages: Sequence[ModelMessage],
        tools: Sequence[ToolSpec] | None = None,
    ) -> ModelResponse:
        return self._reply(messages)


def _run(tmp_path: Path, router: ReadImageRouter) -> tuple[RuntimeOrchestrator, PromptEnvelope]:
    (tmp_path / "shot.png").write_bytes(PNG_BYTES)
    store = SQLiteStore(tmp_path)
    writer = EventLogWriter(store)
    broker = ToolBroker(
        workspace_root=tmp_path,
        policy_engine=PolicyEngine(StaticPolicyConfig(tmp_path)),
        store=store,
        writer=writer,
    )
    orchestrator = RuntimeOrchestrator(
        workspace_root=tmp_path,
        writer=writer,
        tool_broker=broker,
        model_router=router,  # type: ignore[arg-type]
    )
    envelope = PromptEnvelope(
        request_id=new_id("req_"),
        session_id=new_id("sess_"),
        turn_id=new_id("turn_"),
        client=ClientMetadata(type="test_harness", name="tests", version="0.0.0"),
        user=UserMetadata(),
        prompt=PromptPayload(text="what is in shot.png?"),
        options=PromptOptions(),
    )
    orchestrator.handle(envelope)
    return orchestrator, envelope


def _events(orchestrator: RuntimeOrchestrator, session_id: str) -> str:
    return orchestrator.writer.path_for_session(session_id).read_text(encoding="utf-8")


def test_vision_model_sees_the_image_after_the_tool_result(tmp_path: Path) -> None:
    router = ReadImageRouter(vision=True)
    orchestrator, envelope = _run(tmp_path, router)
    assert len(router.seen) == 2, "the model was asked again after the read"
    second: list[Any] = list(router.seen[1])
    tool_index = next(i for i, m in enumerate(second) if m.role == "tool")
    image_messages = [m for m in second if m.images]
    assert len(image_messages) == 1
    image_message = image_messages[0]
    assert second.index(image_message) > tool_index
    assert image_message.role == "user" and "untrusted" in image_message.content
    assert image_message.images[0].media_type == "image/png"
    assert image_message.images[0].base64_data == base64.b64encode(PNG_BYTES).decode()
    assert base64.b64encode(PNG_BYTES).decode() not in _events(orchestrator, envelope.session_id)


def test_model_without_vision_gets_a_note_not_the_image(tmp_path: Path) -> None:
    router = ReadImageRouter(vision=False)
    _run(tmp_path, router)
    second = list(router.seen[1])
    assert all(not m.images for m in second)
    assert any("cannot see images" in m.content for m in second if m.role == "user")
