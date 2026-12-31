"""Provider breadth: the OpenAI-compatible hosted APIs.

Each is an ordinary profile, so the connect dialog, the vault, the catalogue,
readiness, the hosted-model gate and the egress rule apply to it unchanged.
What has to be true of every one: it is off until the owner opens the gate,
it needs a key, the key travels as a bearer token to that provider's own host
and nowhere else, and its catalogue is read like any OpenAI-compatible one,
unless it documents no route for that.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urlparse

import httpx
import pytest

from raiker.models.contracts import ModelMessage, ModelRequest, ToolSpec
from raiker.models.exceptions import ProviderConfigurationError, ProviderPolicyError
from raiker.models.factory import ModelProviderFactory
from raiker.models.registry import ModelProfileRegistry, profile_with_model

#: profile id → the host its key may be sent to. The first eight were verified
#: live 2026-10-18; the rest come from each provider's documentation, 2026-12-29.
PRESETS = {
    "deepseek-hosted": "api.deepseek.com",
    "groq-hosted": "api.groq.com",
    "mistral-hosted": "api.mistral.ai",
    "xai-hosted": "api.x.ai",
    "together-hosted": "api.together.xyz",
    "fireworks-hosted": "api.fireworks.ai",
    "nvidia-nim-hosted": "integrate.api.nvidia.com",
    "cerebras-hosted": "api.cerebras.ai",
    "zai-hosted": "api.z.ai",
    "moonshot-hosted": "api.moonshot.ai",
    "qwen-hosted": "dashscope-intl.aliyuncs.com",
    "minimax-hosted": "api.minimax.io",
    "perplexity-hosted": "api.perplexity.ai",
}

#: Providers that document no route to list models: their names ship in the profile.
PUBLISHED = {"zai-hosted", "qwen-hosted"}


def _profile(profile_id: str):  # type: ignore[no-untyped-def]
    return ModelProfileRegistry.load().resolve_profile_id(profile_id)


@pytest.mark.parametrize("profile_id", sorted(PRESETS))
def test_each_preset_is_off_and_keyed_until_the_owner_connects_it(profile_id: str) -> None:
    profile = _profile(profile_id)
    assert profile.raw["default_state"] == "disabled_until_policy_approved"
    assert profile.raw["requires_api_key"] is True
    assert profile.local_only is False
    with pytest.raises(ProviderPolicyError):
        ModelProviderFactory(connection={"api_key": "k"}).resolve(profile, require_model=False)
    # Gate open and host authorised, but no key: refused for the key.
    with pytest.raises(ProviderConfigurationError):
        ModelProviderFactory(
            allow_hosted_provider=True,
            allow_policy_gated_provider=True,
            connection={"endpoint": str(profile.raw["endpoint"])},
        ).resolve(profile, require_model=False)


@pytest.mark.parametrize(("profile_id", "host"), sorted(PRESETS.items()))
def test_the_key_goes_as_a_bearer_token_to_that_providers_host_only(
    profile_id: str, host: str
) -> None:
    resolved = ModelProviderFactory(
        allow_hosted_provider=True,
        allow_policy_gated_provider=True,
        connection={"api_key": "sk-test"},
    ).resolve(_profile(profile_id), require_model=False)
    assert resolved.headers["Authorization"] == "Bearer sk-test"
    assert urlparse(resolved.endpoint).scheme == "https"
    assert urlparse(resolved.endpoint).hostname == host
    assert resolved.endpoint_kind == "remote_hosted"


@pytest.mark.parametrize("profile_id", sorted(set(PRESETS) - PUBLISHED))
def test_each_preset_lists_its_catalogue_like_any_openai_compatible_api(profile_id: str) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"object": "list", "data": [{"id": "model-a"}, {"id": "model-b"}]})

    factory = ModelProviderFactory(
        allow_hosted_provider=True,
        allow_policy_gated_provider=True,
        connection={"api_key": "sk-test"},
        client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    provider = factory.create(_profile(profile_id), require_model=False)
    models = asyncio.run(provider.list_models())
    assert [model.id for model in models] == ["model-a", "model-b"]
    assert seen[0].url.host == PRESETS[profile_id]
    assert seen[0].url.path.endswith("/models")
    assert seen[0].headers["Authorization"] == "Bearer sk-test"


def _factory(handler: Callable[[httpx.Request], httpx.Response]) -> ModelProviderFactory:
    return ModelProviderFactory(
        allow_hosted_provider=True,
        allow_policy_gated_provider=True,
        connection={"api_key": "sk-test"},
        client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )


@pytest.mark.parametrize("profile_id", sorted(PUBLISHED))
def test_a_provider_with_no_list_route_offers_its_documented_models_and_claims_no_contact(
    profile_id: str,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"contacted {request.url}")

    profile = _profile(profile_id)
    assert str(profile.raw["published_models_source"]).startswith("https://")
    provider = _factory(handler).create(profile, require_model=False)
    models = asyncio.run(provider.list_models())
    assert [model.id for model in models] == profile.raw["published_models"]
    health = asyncio.run(provider.health())
    assert health.detail == "model_listing_unsupported"
    assert (health.available, health.enabled_for_runtime) == (False, False)


def test_a_connectivity_check_never_counts_documented_models(tmp_path: Path) -> None:
    from raiker.runtime.authority.models import Principal, PrincipalType
    from raiker.runtime.authority.router import GovernedAction
    from raiker.runtime.executors.models_runtime import HostedModelRuntimeExecutor

    def prober(*_: object) -> dict:
        raise AssertionError("probed")

    action = GovernedAction(
        action_id="action-1",
        principal_id="owner",
        action_type="connectivity_check",
        tool_or_service_name="hosted_model_runtime",
        arguments={"operation": "connectivity_check", "profile_id": "zai-hosted"},
    )
    owner = Principal(principal_id="owner", principal_type=PrincipalType.HUMAN, display_name="Owner")
    result = HostedModelRuntimeExecutor(tmp_path, prober=prober).execute(action, owner)
    assert (result.ok, result.reason_code) == (False, "connectivity_check_unsupported:zai")


@pytest.mark.parametrize(
    ("profile_id", "path"),
    [
        ("zai-hosted", "/api/paas/v4/chat/completions"),
        ("moonshot-hosted", "/v1/chat/completions"),
        ("qwen-hosted", "/compatible-mode/v1/chat/completions"),
        ("minimax-hosted", "/v1/chat/completions"),
        ("perplexity-hosted", "/orchestrator/v1/chat/completions"),
    ],
)
def test_the_request_has_the_shape_each_provider_documents(profile_id: str, path: str) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200, json={"choices": [{"message": {"content": "hi"}, "finish_reason": "stop"}]}
        )

    provider = _factory(handler).create(profile_with_model(_profile(profile_id), "model-a"))
    tool = ToolSpec("read_file", "Read a file.", {"type": "object", "properties": {}})
    request = ModelRequest(
        profile_id, provider.provider, "model-a", [ModelMessage("user", "hi")], [tool],
        temperature=0.2, max_tokens=99, stream=False,
    )
    asyncio.run(provider.chat(request))
    body = json.loads(seen[0].content)
    assert seen[0].url.path == path
    assert body["tools"][0]["function"]["name"] == "read_file"
    assert body["tool_choice"] == "auto"
    # Moonshot refuses a temperature other than its own, and these three ask
    # for the newer name of the output limit.
    fixed = profile_id in {"moonshot-hosted", "minimax-hosted", "perplexity-hosted"}
    assert ("temperature" not in body) is fixed
    assert body["max_completion_tokens" if fixed else "max_tokens"] == 99
