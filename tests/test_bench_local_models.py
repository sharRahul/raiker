# SPDX-License-Identifier: Apache-2.0
"""The local-model benchmark scores runs correctly against a scripted fake model."""

from __future__ import annotations

import argparse
import json
from typing import Any

import httpx
import pytest

from scripts import bench_local_models as bench

TARGET = bench.Target("fake", "http://fake/v1", "fake-model")


def _reply(message: dict[str, Any]) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "choices": [{"message": message}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 20},
        },
    )


def _call(name: str, args: dict[str, Any], call_id: str = "c1") -> dict[str, Any]:
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(args)},
    }


def _client(script: list[dict[str, Any]]) -> httpx.Client:
    replies = iter(script)

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/chat/completions"
        return _reply(next(replies))

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_target_parse() -> None:
    target = bench.Target.parse("qwen=http://localhost:8080/v1/#qwen3.5-9b")
    assert target == bench.Target("qwen", "http://localhost:8080/v1", "qwen3.5-9b")
    with pytest.raises(argparse.ArgumentTypeError):
        bench.Target.parse("no-model-here")


def test_tool_task_needs_expected_tool_and_required_arguments() -> None:
    task = bench.TOOL_TASKS[0]  # read README.md
    good = bench.run_tool_task(
        _client([{"content": "", "tool_calls": [_call("read_file", {"path": "README.md"})]}]),
        TARGET,
        task,
        0,
    )
    assert good.success and good.trail == ["read_file"]

    missing = bench.run_tool_task(
        _client([{"content": "", "tool_calls": [_call("read_file", {})]}]), TARGET, task, 0
    )
    assert not missing.success and "path" in missing.detail

    text = bench.run_tool_task(_client([{"content": "Sure."}]), TARGET, task, 0)
    assert not text.success and text.trail == ["text"]


def test_build_task_passes_only_when_tests_pass() -> None:
    task = bench.BUILD_TASKS[0]  # off-by-one in stats.py
    fixed = bench.run_build_task(
        _client(
            [
                {"content": "", "tool_calls": [_call("read_file", {"path": "stats.py"})]},
                {
                    "content": "",
                    "tool_calls": [
                        _call(
                            "edit_file",
                            {
                                "path": "stats.py",
                                "old_text": "len(values) - 1",
                                "new_text": "len(values)",
                            },
                        )
                    ],
                },
                {
                    "content": "",
                    "tool_calls": [_call("run_command", {"command": "python -m pytest -q"})],
                },
                {"content": "Fixed."},
            ]
        ),
        TARGET,
        task,
        0,
        max_steps=8,
    )
    assert fixed.success, fixed.detail
    assert fixed.trail == ["read_file", "edit_file", "run_command", "text"]
    assert fixed.steps == 4 and fixed.completion_tokens == 80

    gave_up = bench.run_build_task(
        _client([{"content": "Looks fine to me."}]), TARGET, task, 0, max_steps=8
    )
    assert not gave_up.success


def test_sandbox_refuses_paths_outside_and_other_commands() -> None:
    sandbox = bench.Sandbox(bench.BUILD_TASKS[0])
    try:
        assert sandbox.execute("read_file", {"path": "../../etc/passwd"}).startswith("Error")
        assert "only runs the test suite" in sandbox.execute("run_command", {"command": "rm -rf /"})
        assert "not available" in sandbox.execute("git_push", {})
    finally:
        sandbox.close()


def test_long_task_checks_recall() -> None:
    hit = bench.run_long_task(_client([{"content": "It rotates on Thursday."}]), TARGET, 2000, 0)
    miss = bench.run_long_task(_client([{"content": "Monday."}]), TARGET, 2000, 0)
    assert hit.success and not miss.success


def test_summary_and_markdown() -> None:
    results = [
        bench.Result(
            "a", "tools", "read", 0, success=True, steps=1, completion_tokens=50, latency_s=1.0
        ),
        bench.Result(
            "a", "build", "fix", 0, success=False, steps=2, completion_tokens=50, latency_s=1.0
        ),
    ]
    rows = bench.summarize(results, {"a": 9000})
    assert rows == [
        {
            "model": "a",
            "tools": "1/1",
            "build": "0/1",
            "errors": 0,
            "output_tok_per_s": 50.0,
            "median_call_latency_s": 0.75,
            "peak_gpu_mib": 9000,
        }
    ]
    assert "| a | 1/1 | 0/1 |" in bench.markdown(rows)
