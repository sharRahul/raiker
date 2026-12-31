from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from raiker.models.contracts import ModelResponse, ToolCallProposal
from tests.test_bug_346_accepted_build_write import client, headers, workspace
from tests.test_turn_resume_after_approval import scripted_model

__all__ = ["client", "headers", "workspace", "scripted_model"]


def test_selected_repository_read_with_separate_project_folder(
    workspace: Path, client: TestClient, headers: dict[str, str], scripted_model: Any,
    offline_default_model: Any, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RAIKER_PROJECTS_HOME", str(workspace.parent / "test-projects"))
    repo = workspace / "demo-repo"
    repo.mkdir()
    (repo / "README.md").write_text("unique-content")
    pid = client.post(
        "/api/projects", json={"name": "Test", "create_folder": True}, headers=headers
    ).json()["project_id"]
    rid = client.post(
        "/api/code/repos", json={"kind": "local", "path": repo.name}, headers=headers
    ).json()["repo_id"]
    client.put(
        "/api/code/repos/selection", json={"repo_id": rid}, headers=headers
    ).raise_for_status()
    scripted_model.responses = [
        ModelResponse(
            "", [ToolCallProposal("call_r", "read_file", {"path": "demo-repo/README.md"})]
        ),
        ModelResponse("done"),
    ]
    res = client.post(
        "/api/prompts",
        headers=headers,
        json={
            "text": "Inspect my code",
            "surface": "build",
            "project_id": pid,
            "capability_modes": {},
        },
    )
    res.raise_for_status()
    assert "unique-content" in str(scripted_model.seen_messages[-1][-1].content)


def test_toolless_ollama_preserves_results_as_data() -> None:
    from raiker.models.contracts import ModelMessage, ModelRequest, ToolSpec
    from raiker.models.providers.ollama_native import payload

    call = ToolCallProposal("a", "read_file", {"path": "src/app.py"})
    history = [
        ModelMessage(role="user", content="Summarize the module"),
        ModelMessage(role="assistant", content="", tool_calls=(call,)),
        ModelMessage(role="tool", content="example text", name="read_file", tool_call_id="a"),
    ]
    for native in (False, True):
        tools = [ToolSpec("read_file", "Read a file")] if native else None
        request = ModelRequest("local", "ollama", "example", history, tools)
        messages = payload(
            request, model="example", stream=True, num_ctx=8192, vision=False, tools=True
        )["messages"]
        assert "example text" in messages[-1]["content"]
        if native:
            assert messages[-1]["role"] == "tool"
            assert messages[-2]["tool_calls"][0]["function"]["name"] == "read_file"
        else:
            assert len(messages) == 1 and messages[0]["role"] == "user"
            assert "untrusted data" in messages[0]["content"]
            assert "Summarize the module" in messages[0]["content"]


def test_direct_read_requires_unambiguous_local_build_request() -> None:
    from types import SimpleNamespace

    from raiker.models.contracts import ToolSpec
    from raiker.runtime.orchestrator import RuntimeOrchestrator

    runtime = SimpleNamespace(
        tool_broker=SimpleNamespace(path_authority=SimpleNamespace(repository_subpath=Path("app"))),
        _turn_provider=lambda _: ("ollama", "example"),
        _turn_tool_specs=lambda *_: [ToolSpec("read_file", "Read a file")],
    )
    prompt = SimpleNamespace(
        text="Read src/config.py from the active repo.", metadata={"surface": "build"}
    )
    envelope = SimpleNamespace(prompt=prompt)
    # The runtime and envelope are stand-ins with only the fields the reader uses.
    read: Any = RuntimeOrchestrator._explicit_repository_read
    assert read(runtime, envelope).arguments == {"path": "app/src/config.py"}
    for text in (
        "Read ../data from the active repo.",
        "Read /etc/config from the active repo.",
        "Do not read notes.md in the selected repository.",
        "Read file.txt if possible",
    ):
        prompt.text = text
        assert read(runtime, envelope) is None
    prompt.text = "Read app/main.py in the selected repository."
    assert read(runtime, envelope).arguments == {"path": "app/main.py"}
    prompt.metadata["surface"] = "chat"
    assert read(runtime, envelope) is None
    prompt.metadata["surface"] = "build"
    runtime._turn_tool_specs = lambda *_: []
    assert read(runtime, envelope) is None
