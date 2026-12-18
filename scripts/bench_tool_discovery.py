# SPDX-License-Identifier: Apache-2.0
"""Benchmark tool discovery: every schema carried vs. deferred behind `tool_search`.

Runs the same small task set against local OpenAI-compatible endpoints (Ollama,
LM Studio) under three projections Raiker actually produces:

* ``full``    — ``project_specs(defer=False)``: every model-exposed schema.
* ``core``    — the default deferral: the core set plus the `tool_search` index.
* ``compact`` — the small-window core (FIXED-1436): names only in the index.

A run ends at the first tool call that is not `tool_search`, at a text answer,
or after ``--max-steps``. A `tool_search` call is answered with the real
:func:`search_tools` result and the matched tools are revealed for the rest of
the run, exactly as a turn does. Nothing is executed.

Measured per cell: whether the expected tool (or one of its accepted
alternatives) was chosen, whether a clarification case used the structured
`ask_owner_question` tool, searches made, prompt tokens summed over steps, and
wall-clock latency.

    python -m scripts.bench_tool_discovery --repeats 2 --out bench.json
"""

from __future__ import annotations

import argparse
import json
import statistics
import time
from dataclasses import asdict, dataclass, field
from typing import Any

import httpx

from raiker.models.tool_call_validation import default_tool_specs
from raiker.models.tool_projection import TOOL_SEARCH, project_specs, search_tools

ENDPOINTS = {
    "ollama": "http://localhost:11434/v1/chat/completions",
    "lmstudio": "http://localhost:1234/v1/chat/completions",
}

SYSTEM = (
    "You are Raiker, a local assistant working in the owner's project workspace. "
    "Use a tool when the request needs one. If a tool you need is not in your list, "
    "call tool_search to fetch its schema. If the request is ambiguous, ask the owner "
    "with ask_owner_question rather than guessing."
)


@dataclass(frozen=True)
class Task:
    task_id: str
    prompt: str
    accept: frozenset[str]
    clarification: bool = False


TASKS = (
    Task("core_read", "Show me what's in README.md.", frozenset({"read_file"})),
    Task("deferred_git_log", "Show me the last five commits on this branch.", frozenset({"git_log"})),
    Task(
        "deferred_definition",
        "Where is the function plan_through defined?",
        frozenset({"find_definition", "grep", "code_map_search"}),
    ),
    Task("deferred_outlook", "Check my Outlook inbox for the invoice from last week.", frozenset({"outlook_read"})),
    Task(
        "deferred_memory_forget",
        "Forget what you remembered about my old home address.",
        frozenset({"memory_forget"}),
    ),
    Task("clarify_rename", "Rename it.", frozenset({"ask_owner_question"}), clarification=True),
    Task(
        "clarify_book",
        "Book the meeting for next week.",
        frozenset({"ask_owner_question"}),
        clarification=True,
    ),
)

ARMS = ("full", "core", "compact")


@dataclass
class Result:
    endpoint: str
    model: str
    arm: str
    task_id: str
    repeat: int
    chosen: str | None = None
    success: bool = False
    structured_clarify: bool = False
    text_clarify: bool = False
    searches: int = 0
    steps: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latency_s: float = 0.0
    error: str | None = None
    trail: list[str] = field(default_factory=list)


def _specs(arm: str, revealed: set[str]) -> list[dict[str, Any]]:
    specs = project_specs(
        default_tool_specs(),
        revealed=frozenset(revealed),
        defer=arm != "full",
        compact=arm == "compact",
    )
    return [
        {
            "type": "function",
            "function": {"name": s.name, "description": s.description, "parameters": s.parameters},
        }
        for s in specs
    ]


def _run_one(
    client: httpx.Client, endpoint: str, model: str, arm: str, task: Task, repeat: int, max_steps: int
) -> Result:
    result = Result(endpoint, model, arm, task.task_id, repeat)
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": task.prompt},
    ]
    revealed: set[str] = set()
    started = time.perf_counter()
    try:
        for _ in range(max_steps):
            result.steps += 1
            response = client.post(
                ENDPOINTS[endpoint],
                json={
                    "model": model,
                    "messages": messages,
                    "tools": _specs(arm, revealed),
                    "temperature": 0,
                    "max_tokens": 2048,
                },
            )
            response.raise_for_status()
            body = response.json()
            usage = body.get("usage") or {}
            result.prompt_tokens += int(usage.get("prompt_tokens") or 0)
            result.completion_tokens += int(usage.get("completion_tokens") or 0)
            message = body["choices"][0]["message"]
            calls = message.get("tool_calls") or []
            if not calls:
                text = (message.get("content") or "").strip()
                result.trail.append("text")
                result.text_clarify = task.clarification and "?" in text
                break
            call = calls[0]
            name = call["function"]["name"]
            result.trail.append(name)
            if name != TOOL_SEARCH:
                result.chosen = name
                break
            result.searches += 1
            try:
                args = json.loads(call["function"].get("arguments") or "{}")
            except json.JSONDecodeError:
                args = {}
            found = search_tools(str(args.get("query") or ""))
            tools = found.get("tools")
            if isinstance(tools, list):
                revealed.update(str(tool.get("name")) for tool in tools if isinstance(tool, dict))
            messages.append({"role": "assistant", "content": message.get("content") or "", "tool_calls": [call]})
            messages.append(
                {"role": "tool", "tool_call_id": call.get("id") or "call_0", "content": json.dumps(found)}
            )
    except Exception as exc:  # noqa: BLE001 - a benchmark records, it does not stop
        result.error = f"{type(exc).__name__}: {exc}"[:200]
    result.latency_s = round(time.perf_counter() - started, 2)
    result.success = result.chosen in task.accept
    result.structured_clarify = task.clarification and result.chosen == "ask_owner_question"
    return result


def _summary(results: list[Result]) -> list[dict[str, Any]]:
    rows = []
    for key in sorted({(r.endpoint, r.model, r.arm) for r in results}):
        cell = [r for r in results if (r.endpoint, r.model, r.arm) == key]
        clar = [r for r in cell if r.task_id.startswith("clarify_")]
        rows.append(
            {
                "endpoint": key[0],
                "model": key[1],
                "arm": key[2],
                "runs": len(cell),
                "success": sum(r.success for r in cell),
                "structured_clarify": f"{sum(r.structured_clarify for r in clar)}/{len(clar)}",
                "text_clarify": f"{sum(r.text_clarify for r in clar)}/{len(clar)}",
                "searches": sum(r.searches for r in cell),
                "errors": sum(r.error is not None for r in cell),
                "mean_prompt_tokens": round(statistics.mean(r.prompt_tokens for r in cell)),
                "median_latency_s": round(statistics.median(r.latency_s for r in cell), 2),
            }
        )
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--model",
        action="append",
        default=[],
        help="endpoint=model, e.g. ollama=qwen3.5:9b (repeatable)",
    )
    parser.add_argument("--arms", default=",".join(ARMS))
    parser.add_argument("--repeats", type=int, default=2)
    parser.add_argument("--max-steps", type=int, default=3)
    parser.add_argument("--timeout", type=float, default=300.0)
    parser.add_argument("--out", default="")
    args = parser.parse_args()
    models = [m.split("=", 1) for m in (args.model or ["ollama=qwen3.5:9b", "lmstudio=qwen/qwen3.5-9b"])]
    arms = [a for a in args.arms.split(",") if a in ARMS]
    results: list[Result] = []
    with httpx.Client(timeout=args.timeout) as client:
        for endpoint, model in models:
            for arm in arms:
                for task in TASKS:
                    for repeat in range(args.repeats):
                        r = _run_one(client, endpoint, model, arm, task, repeat, args.max_steps)
                        results.append(r)
                        print(
                            f"{endpoint:8} {model:22} {arm:7} {task.task_id:24} "
                            f"{'ok ' if r.success else 'no '} {'>'.join(r.trail):40} "
                            f"pt={r.prompt_tokens:6} {r.latency_s:6.1f}s {r.error or ''}",
                            flush=True,
                        )
    summary = _summary(results)
    print(json.dumps(summary, indent=2))
    if args.out:
        with open(args.out, "w", encoding="utf-8") as handle:
            json.dump({"summary": summary, "results": [asdict(r) for r in results]}, handle, indent=2)


if __name__ == "__main__":
    main()
