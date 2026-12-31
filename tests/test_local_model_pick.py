"""The one named local model: chosen by memory, stopped by disk, never downloaded unasked."""

from __future__ import annotations

import asyncio
import json
from importlib.resources import files
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

import raiker.api.routes_models as model_routes
from raiker.api.app import create_app
from raiker.api.sessions import ApiSessionStore
from raiker.app import system_check
from raiker.cli.principal_resolver import bootstrap_owner
from raiker.contracts.ids import utc_now
from raiker.models import local_picks, local_service
from raiker.models.local_operations import (
    ModelOperationRequest,
    ModelOperationService,
)
from raiker.models.registry import ModelProfileRegistry
from raiker.storage.sqlite import SQLiteStore

GIB = 1024**3
NINE = "qwen3.5:9b-q4_K_M"


def _machine(
    monkeypatch: pytest.MonkeyPatch,
    *,
    memory: int | None = 16 * GIB,
    free: int | None = 100 * GIB,
    models: tuple[str, ...] | None = (),
    installed: bool = True,
) -> None:
    """A machine as measured; ``models=None`` is an Ollama that is not running."""
    monkeypatch.setattr(system_check, "total_memory_bytes", lambda: memory)
    monkeypatch.setattr(system_check, "detect_acceleration", lambda machine=None: ("none", ""))
    monkeypatch.setattr(
        system_check, "installed_runtimes",
        lambda workspace_root=None: [{"runtime": "ollama", "present": installed, "executable": None}],
    )
    monkeypatch.setattr(local_picks, "free_bytes", lambda folder: free)
    monkeypatch.setattr(
        local_service, "probe",
        lambda runtime, endpoint, **_: local_service.ServiceLiveness(
            runtime, endpoint, models is not None, models or (), utc_now()
        ),
    )


def test_every_reviewed_pick_is_an_exact_tag_the_pull_route_accepts() -> None:
    raw = json.loads(files("raiker.config").joinpath("local-model-picks.json").read_text("utf-8"))
    assert raw["source"].startswith("https://ollama.com/library/")
    sizes = [item["download_bytes"] for item in raw["picks"]]
    assert sizes == sorted(sizes)
    for item in raw["picks"]:
        # A quantisation in the tag: a bare size tag is a default that can move.
        assert item["model"].endswith("-q4_K_M")
        assert model_routes._OLLAMA_MODEL.fullmatch(item["model"])
        assert item["model"] not in item["same_model"]
        # The weights must leave room on the machine they are recommended for.
        assert item["download_bytes"] < item["min_memory_gb"] * GIB * 0.6
    assert ModelProfileRegistry.load().resolve_profile_id(local_picks.PROFILE_ID).provider == "ollama"


@pytest.mark.parametrize(
    ("memory", "acceleration", "model"),
    [
        (None, "metal", None),
        (4 * GIB, "metal", None),
        (8 * GIB, "none", "qwen3.5:4b-q4_K_M"),
        (int(15.4 * GIB), "none", NINE),
        (64 * GIB, "none", NINE),
        (32 * GIB, "metal", "qwen3.5:27b-q4_K_M"),
    ],
)
def test_the_largest_model_that_fits_is_chosen(
    memory: int | None, acceleration: str, model: str | None
) -> None:
    pick = local_picks.choose(memory, acceleration)
    assert (pick.model if pick else None) == model


def test_nothing_is_named_when_nothing_fits(monkeypatch: pytest.MonkeyPatch) -> None:
    _machine(monkeypatch, memory=4 * GIB)
    answer = local_picks.current()
    assert (answer.state, answer.pick) == ("no_fit", None)


def test_too_little_disk_is_said_with_both_figures(monkeypatch: pytest.MonkeyPatch) -> None:
    _machine(monkeypatch, free=5 * GIB)
    answer = local_picks.current()
    assert answer.state == "no_disk"
    assert answer.free_bytes == 5 * GIB
    assert answer.pick is not None and answer.needed_bytes is not None
    assert answer.needed_bytes > answer.pick.download_bytes


def test_a_disk_that_cannot_be_measured_does_not_block(monkeypatch: pytest.MonkeyPatch) -> None:
    _machine(monkeypatch, free=None)
    assert local_picks.current().state == "ready"


def test_a_model_already_here_is_used_whatever_the_disk_says(monkeypatch: pytest.MonkeyPatch) -> None:
    _machine(monkeypatch, free=0, models=("llama3:latest", NINE))
    assert (local_picks.current().state, local_picks.current().installed_model) == ("installed", NINE)
    # The same model in another packaging is used rather than downloaded again.
    _machine(monkeypatch, free=0, models=("qwen3.5:9b-mlx",))
    assert local_picks.current().installed_model == "qwen3.5:9b-mlx"
    # A different size is a different model.
    _machine(monkeypatch, models=("qwen3.5:4b",))
    assert local_picks.current().state == "ready"


def test_a_missing_and_a_stopped_server_are_told_apart(monkeypatch: pytest.MonkeyPatch) -> None:
    _machine(monkeypatch, models=None, installed=False)
    assert local_picks.current().state == "server_missing"
    _machine(monkeypatch, models=None, installed=True)
    assert local_picks.current().state == "server_stopped"


def test_free_space_is_measured_where_ollama_keeps_models(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OLLAMA_MODELS", str(tmp_path / "not" / "yet"))
    folder = local_picks.ollama_models_dir()
    assert folder == tmp_path / "not" / "yet"
    assert local_picks.free_bytes(folder) is not None
    assert not folder.exists()


def _client(tmp_path: Path) -> tuple[TestClient, dict[str, str], Path]:
    workspace = tmp_path / "pick-api"
    workspace.mkdir()
    bootstrap_owner("owner", "Owner", workspace_root=workspace)
    token, _ = ApiSessionStore(workspace).create_session("principal_owner")
    return TestClient(create_app(workspace)), {"Authorization": f"Bearer {token}"}, workspace


def test_reading_the_pick_needs_a_session_and_starts_no_download(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _machine(monkeypatch)
    client, headers, _workspace = _client(tmp_path)
    assert client.get("/api/local-model-pick").status_code == 401
    body = client.get("/api/local-model-pick", headers=headers).json()
    assert body["state"] == "ready"
    assert body["pick"]["model"] == NINE
    assert body["pick"]["download_bytes"] == 6550825550
    assert client.get("/api/model-operations", headers=headers).json()["items"] == []


class _Lines(httpx.AsyncByteStream):
    def __init__(self, lines: list[dict[str, object]], after_first: object = None) -> None:
        self._lines, self._after_first = lines, after_first

    async def __aiter__(self):  # type: ignore[no-untyped-def]
        for index, line in enumerate(self._lines):
            yield (json.dumps(line) + "\n").encode()
            if index == 0 and callable(self._after_first):
                self._after_first()


async def _pull(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, lines: list[dict[str, object]], *, cancel: bool = False
) -> tuple[str, str | None, int | None]:
    """The existing pull worker against a stand-in Ollama; nothing is downloaded."""
    workspace = tmp_path / "pull"
    workspace.mkdir()
    service = ModelOperationService(SQLiteStore(workspace))
    operation = service.start(
        "owner", ModelOperationRequest(kind="pull", target=NINE, confirmed=True), payload={"model": NINE}
    )
    after = (lambda: service.cancel("owner", operation.operation_id)) if cancel else None
    real = httpx.AsyncClient

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "127.0.0.1"
        assert json.loads(request.content)["model"] == NINE
        return httpx.Response(200, stream=_Lines(lines, after))

    monkeypatch.setattr(
        model_routes.httpx, "AsyncClient",
        lambda **_: real(transport=httpx.MockTransport(handler)),
    )
    await model_routes._pull_ollama_model(workspace, "owner", operation.operation_id, NINE)
    ended = service.require("owner", operation.operation_id)
    return ended.state, ended.error_code, ended.progress_percent


def test_a_pull_of_the_pick_completes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    lines: list[dict[str, object]] = [
        {"status": "pulling", "total": 100, "completed": 40}, {"status": "success"},
    ]
    state, code, _percent = asyncio.run(_pull(tmp_path, monkeypatch, lines))
    assert (state, code) == ("complete", None)


def test_a_refused_pull_fails_with_its_reason(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    state, code, _percent = asyncio.run(_pull(tmp_path, monkeypatch, [{"error": "pull model manifest"}]))
    assert (state, code) == ("failed", "ollama_pull_failed")


def test_a_cancelled_pull_stays_cancelled(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    lines: list[dict[str, object]] = [
        {"status": "pulling", "total": 100, "completed": 10},
        {"status": "pulling", "total": 100, "completed": 20},
        {"status": "success"},
    ]
    state, _code, _percent = asyncio.run(_pull(tmp_path, monkeypatch, lines, cancel=True))
    assert state == "cancelled"
