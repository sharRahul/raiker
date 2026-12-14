"""2026-12-14 — opt-in cloud transcription for machines too small for a local Whisper.

The request is checked against the OpenAI-compatible ``/audio/transcriptions``
shape both hosted services accept, with a transport stub rather than a real
network call: what matters is the route, the bearer key, the multipart form and
the model that is actually sent.
"""

from __future__ import annotations

import asyncio

import httpx
import pytest
from fastapi.testclient import TestClient

from raiker.api.app import create_app
from raiker.models.connections import put_model_connection
from raiker.models.speech_runtime import (
    SpeechRuntimeError,
    cloud_model_for,
    parse_settings,
    silent_probe_clip,
    transcribe_cloud,
)
from raiker.storage.sqlite import SQLiteStore


def _client_with(handler):  # type: ignore[no-untyped-def]
    return lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler))


def _transcript(*args, **kwargs):  # type: ignore[no-untyped-def]
    return asyncio.run(transcribe_cloud(*args, **kwargs))


def test_the_request_is_the_shared_openai_compatible_shape() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"text": " hello there "})

    text = _transcript(
        "groq-hosted", {"api_key": "gsk_test"}, silent_probe_clip(), language="en",
        client_factory=_client_with(handler),
    )
    assert text == "hello there"
    request = seen[0]
    assert str(request.url) == "https://api.groq.com/openai/v1/audio/transcriptions"
    assert request.headers["authorization"] == "Bearer gsk_test"
    body = request.content
    assert b'name="file"' in body
    assert b"whisper-large-v3-turbo" in body  # the provider's default
    assert b'name="language"' in body


def test_a_model_only_the_other_provider_serves_is_replaced() -> None:
    assert cloud_model_for("openai-hosted", "whisper-large-v3-turbo") == "whisper-1"
    assert cloud_model_for("groq-hosted", "whisper-1") == "whisper-large-v3-turbo"
    assert cloud_model_for("openai-hosted", "gpt-4o-transcribe") == "gpt-4o-transcribe"
    assert cloud_model_for("openai-hosted", "some-new-model") == "some-new-model"


def test_a_dropped_connection_is_retried_once() -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            raise httpx.ConnectError("reset", request=request)
        return httpx.Response(200, json={"text": "second time"})

    assert _transcript("openai-hosted", {"api_key": "k"}, b"x", client_factory=_client_with(handler)) == "second time"
    assert calls["n"] == 2


@pytest.mark.parametrize(
    ("status_code", "reason"),
    [(401, "speech_cloud_key_rejected"), (429, "speech_cloud_rate_limited"), (500, "speech_cloud_refused")],
)
def test_refusals_are_named(status_code: int, reason: str) -> None:
    with pytest.raises(SpeechRuntimeError) as caught:
        _transcript(
            "openai-hosted", {"api_key": "k"}, b"x",
            client_factory=_client_with(lambda r: httpx.Response(status_code)),
        )
    assert caught.value.reason == reason


def test_nothing_is_sent_without_a_key_or_past_the_size_limit() -> None:
    def never(request: httpx.Request) -> httpx.Response:  # pragma: no cover - must not run
        raise AssertionError("contacted")

    with pytest.raises(SpeechRuntimeError, match="speech_cloud_not_connected"):
        _transcript("openai-hosted", None, b"x", client_factory=_client_with(never))
    with pytest.raises(SpeechRuntimeError, match="speech_audio_too_large"):
        _transcript("openai-hosted", {"api_key": "k"}, b"x" * (25 * 1024 * 1024 + 1), client_factory=_client_with(never))


def test_an_unknown_service_in_settings_is_ignored() -> None:
    assert parse_settings({"transcription_cloud_profile_id": "somewhere-else"}).effective == "unavailable"
    assert parse_settings({"transcription_cloud_profile_id": "openai-hosted"}).effective == "cloud"


def test_a_custom_origin_cannot_receive_the_named_providers_audio() -> None:
    def never(_request: httpx.Request) -> httpx.Response:
        raise AssertionError("a different origin was contacted")

    with pytest.raises(SpeechRuntimeError, match="speech_cloud_destination_refused"):
        _transcript(
            "openai-hosted", {"api_key": "test", "endpoint": "https://gateway.example.invalid/v1"}, b"x",
            client_factory=_client_with(never),
        )


@pytest.fixture()
def client(tmp_path):  # type: ignore[no-untyped-def]
    return TestClient(create_app(tmp_path)), tmp_path


def _owner(client: TestClient) -> tuple[dict[str, str], str]:
    body = client.post("/api/auth/register", json={"username": "rahul", "password": "right-pass-123"}).json()
    return {"Authorization": f"Bearer {body['token']}"}, body.get("principal_id") or body["principal"]["principal_id"]


def test_choosing_a_service_needs_its_connection_first(client) -> None:  # type: ignore[no-untyped-def]
    api, ws = client
    headers, principal = _owner(api)
    refused = api.put("/api/speech/runtime", headers=headers, json={"cloud_profile_id": "openai-hosted"})
    assert refused.status_code == 422
    assert refused.json()["detail"]["reason_code"] == "speech_cloud_not_connected"

    put_model_connection(SQLiteStore(ws), principal, "openai-hosted", {
        "api_key": "test", "endpoint": "https://gateway.example.invalid/v1",
    })
    refused = api.put("/api/speech/runtime", headers=headers, json={"cloud_profile_id": "openai-hosted"})
    assert refused.json()["detail"]["reason_code"] == "speech_cloud_destination_refused"
    put_model_connection(SQLiteStore(ws), principal, "openai-hosted", {"api_key": "sk-test"})
    saved = api.put("/api/speech/runtime", headers=headers, json={"cloud_profile_id": "openai-hosted"}).json()
    assert saved["runtime"]["effective"] == "cloud"
    assert saved["runtime"]["cloud_label"] == "OpenAI"
    off = api.put("/api/speech/runtime", headers=headers, json={"cloud_profile_id": ""}).json()
    assert off["runtime"]["effective"] == "unavailable"


def test_an_unknown_service_is_refused(client) -> None:  # type: ignore[no-untyped-def]
    api, _ws = client
    headers, _principal = _owner(api)
    refused = api.put("/api/speech/runtime", headers=headers, json={"cloud_profile_id": "example-hosted"})
    assert refused.json()["detail"]["reason_code"] == "speech_cloud_unknown_provider"


def test_a_clip_goes_to_the_chosen_service(client, monkeypatch: pytest.MonkeyPatch) -> None:  # type: ignore[no-untyped-def]
    api, ws = client
    headers, principal = _owner(api)
    put_model_connection(SQLiteStore(ws), principal, "groq-hosted", {"api_key": "gsk_test"})
    api.put("/api/speech/runtime", headers=headers, json={"cloud_profile_id": "groq-hosted"})
    sent: list[str] = []

    async def fake(profile_id, connection, audio, **kwargs):  # type: ignore[no-untyped-def]
        sent.append(profile_id)
        assert connection == {"api_key": "gsk_test"}
        return "from the cloud"

    monkeypatch.setattr("raiker.api.routes_speech.transcribe_cloud", fake)
    audio_headers = {**headers, "content-type": "audio/wav"}
    clip = silent_probe_clip()
    local = api.post("/api/speech/transcribe", headers=audio_headers, content=clip)
    assert local.status_code == 422
    assert local.json()["detail"]["reason_code"] == "speech_runtime_not_configured"
    stale = api.post("/api/speech/transcribe?cloud_profile=openai-hosted", headers=audio_headers, content=clip)
    assert stale.status_code == 409
    assert stale.json()["detail"]["reason_code"] == "speech_cloud_selection_changed"
    assert sent == []
    answered = api.post("/api/speech/transcribe?cloud_profile=groq-hosted", headers=audio_headers, content=clip)
    assert answered.status_code == 200, answered.text
    assert answered.json() == {"text": "from the cloud"}
    assert sent == ["groq-hosted"]
