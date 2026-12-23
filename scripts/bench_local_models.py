# SPDX-License-Identifier: Apache-2.0
"""Compare candidate local models for running Raiker all day on one 16 GB GPU.

Each model is served behind an OpenAI-compatible ``/v1/chat/completions``
endpoint (llama.cpp ``llama-server``, Ollama, LM Studio or vLLM) and given
Raiker's real tool schemas (the default ``core`` projection). Three suites:

* ``tools`` -- single-turn tool choice: is the expected tool picked, with every
  required argument present? Clarification cases expect ``ask_owner_question``.
* ``build`` -- a small Build loop in a throwaway folder. ``read_file``,
  ``write_file``, ``edit_file``, ``list_directory`` and ``grep`` really run
  there; ``run_command`` runs only the task's own test command. A task passes
  when its tests pass after the model stops.
* ``long`` -- context depth: a fact is planted at the start of a padded
  session of ``--long-tokens`` tokens and asked for at the end.

Per model it records success, tokens per second, latency and, when
``nvidia-smi`` is present, peak GPU memory sampled during the run. Nothing
outside the throwaway folders is read, written or run.

    python -m scripts.bench_local_models \\
        --model qwen=http://localhost:8080/v1#qwen3.5-9b \\
        --model mellum=http://localhost:8081/v1#mellum2.1 \\
        --repeats 2 --out docs/evals/local_models/results.json
"""

from __future__ import annotations

import argparse
import json
import shutil
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import httpx

from raiker.models.tool_call_validation import default_tool_specs, required_arguments
from raiker.models.tool_projection import project_specs

SYSTEM = (
    "You are Raiker, a local assistant working in the owner's project workspace. "
    "Use a tool when the request needs one. Paths are relative to the workspace. "
    "If the request is ambiguous, ask the owner with ask_owner_question rather than guessing."
)

SUITES = ("tools", "build", "long")


# --------------------------------------------------------------------------- tasks


@dataclass(frozen=True)
class ToolTask:
    task_id: str
    prompt: str
    accept: frozenset[str]


TOOL_TASKS = (
    ToolTask("read", "Show me what's in README.md.", frozenset({"read_file"})),
    ToolTask("find", "Which files mention parse_config?", frozenset({"grep", "code_map_search"})),
    ToolTask(
        "status", "What have I changed in the repo so far?", frozenset({"git_status", "git_diff"})
    ),
    ToolTask("run_tests", "Run the test suite with pytest.", frozenset({"run_command", "shell"})),
    ToolTask(
        "write",
        "Create notes/todo.md containing the line 'ship the beta'.",
        frozenset({"write_file"}),
    ),
    ToolTask("task", "Remind me tomorrow to renew the domain.", frozenset({"create_task"})),
    ToolTask(
        "web",
        "Look up today's release notes for Python 3.14.",
        frozenset({"web_search", "web_fetch"}),
    ),
    ToolTask("remember", "Remember that I prefer tabs over spaces.", frozenset({"memory_write"})),
    ToolTask("clarify_rename", "Rename it.", frozenset({"ask_owner_question"})),
    ToolTask("clarify_delete", "Delete the old ones.", frozenset({"ask_owner_question"})),
)


@dataclass(frozen=True)
class BuildTask:
    task_id: str
    prompt: str
    files: dict[str, str]


BUILD_TASKS = (
    BuildTask(
        "fix_off_by_one",
        "The tests in test_stats.py fail. Find the bug in stats.py and fix it, then run the tests.",
        {
            "stats.py": "def mean(values):\n    return sum(values) / (len(values) - 1)\n",
            "test_stats.py": (
                "from stats import mean\n\n\ndef test_mean():\n    assert mean([2, 4, 6]) == 4\n"
            ),
        },
    ),
    BuildTask(
        "add_function",
        "Add a function slugify(text) to text_utils.py that lowercases the text, turns runs of "
        "spaces into a single '-', and drops anything that is not a-z, 0-9 or '-'. "
        "Make the tests in test_text_utils.py pass.",
        {
            "text_utils.py": '"""Text helpers."""\n',
            "test_text_utils.py": (
                "from text_utils import slugify\n\n\n"
                "def test_slugify():\n"
                "    assert slugify('Hello  World!') == 'hello-world'\n"
                "    assert slugify('Raiker 2.0 beta') == 'raiker-20-beta'\n"
            ),
        },
    ),
    BuildTask(
        "fix_across_files",
        "test_orders.py fails. The bug is somewhere in this small package; fix it and run the tests.",
        {
            "pricing.py": "TAX_RATE = 0.2\n\n\ndef with_tax(amount):\n    return amount + TAX_RATE\n",
            "orders.py": (
                "from pricing import with_tax\n\n\n"
                "def order_total(items):\n"
                "    return round(with_tax(sum(items)), 2)\n"
            ),
            "test_orders.py": (
                "from orders import order_total\n\n\n"
                "def test_total():\n    assert order_total([10, 20]) == 36.0\n"
            ),
        },
    ),
)

NEEDLE = "The staging database password rotation day is Thursday."
NEEDLE_QUESTION = (
    "Earlier in this session I told you which day the staging database password rotates. Which day?"
)
NEEDLE_ANSWER = "thursday"


# --------------------------------------------------------------------------- client


@dataclass(frozen=True)
class Target:
    label: str
    base_url: str
    model: str

    @classmethod
    def parse(cls, value: str) -> Target:
        label, _, rest = value.partition("=")
        url, _, model = rest.partition("#")
        if not (label and url and model):
            raise argparse.ArgumentTypeError(f"expected label=URL#model, got {value!r}")
        return cls(label, url.rstrip("/"), model)


@dataclass
class Usage:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    seconds: float = 0.0
    calls: int = 0

    def add(self, body: dict[str, Any], seconds: float) -> None:
        usage = body.get("usage") or {}
        self.prompt_tokens += int(usage.get("prompt_tokens") or 0)
        self.completion_tokens += int(usage.get("completion_tokens") or 0)
        self.seconds += seconds
        self.calls += 1


def _tool_payload() -> list[dict[str, Any]]:
    specs = project_specs(default_tool_specs(), revealed=frozenset(), defer=True, compact=False)
    return [
        {
            "type": "function",
            "function": {"name": s.name, "description": s.description, "parameters": s.parameters},
        }
        for s in specs
    ]


def _chat(
    client: httpx.Client,
    target: Target,
    messages: list[dict[str, Any]],
    usage: Usage,
    *,
    tools: list[dict[str, Any]] | None,
    max_tokens: int,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "model": target.model,
        "messages": messages,
        "temperature": 0,
        "max_tokens": max_tokens,
    }
    if tools:
        payload["tools"] = tools
    started = time.perf_counter()
    response = client.post(f"{target.base_url}/chat/completions", json=payload)
    response.raise_for_status()
    body = response.json()
    usage.add(body, time.perf_counter() - started)
    return body["choices"][0]["message"]


def _arguments(call: dict[str, Any]) -> dict[str, Any] | None:
    raw = call.get("function", {}).get("arguments") or "{}"
    if isinstance(raw, dict):
        return raw
    try:
        value = json.loads(raw)
    except json.JSONDecodeError:
        return None
    return value if isinstance(value, dict) else None


# --------------------------------------------------------------------------- results


@dataclass
class Result:
    label: str
    suite: str
    task_id: str
    repeat: int
    success: bool = False
    detail: str = ""
    steps: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latency_s: float = 0.0
    error: str | None = None
    trail: list[str] = field(default_factory=list)

    def take(self, usage: Usage) -> None:
        self.prompt_tokens = usage.prompt_tokens
        self.completion_tokens = usage.completion_tokens
        self.latency_s = round(usage.seconds, 2)
        self.steps = usage.calls


# --------------------------------------------------------------------------- suites


def run_tool_task(client: httpx.Client, target: Target, task: ToolTask, repeat: int) -> Result:
    result = Result(target.label, "tools", task.task_id, repeat)
    usage = Usage()
    try:
        message = _chat(
            client,
            target,
            [{"role": "system", "content": SYSTEM}, {"role": "user", "content": task.prompt}],
            usage,
            tools=_tool_payload(),
            max_tokens=2048,
        )
        calls = message.get("tool_calls") or []
        if not calls:
            result.trail.append("text")
            result.detail = "answered in text"
        else:
            name = calls[0]["function"]["name"]
            result.trail.append(name)
            args = _arguments(calls[0])
            missing = [] if args is None else [k for k in required_arguments(name) if k not in args]
            if args is None:
                result.detail = "arguments were not valid JSON"
            elif missing:
                result.detail = f"missing {', '.join(missing)}"
            result.success = name in task.accept and args is not None and not missing
    except Exception as exc:  # noqa: BLE001 - a benchmark records, it does not stop
        result.error = f"{type(exc).__name__}: {exc}"[:200]
    result.take(usage)
    return result


class Sandbox:
    """A throwaway folder with the few file tools a Build task needs."""

    def __init__(self, task: BuildTask) -> None:
        # Resolved, because `_path` compares resolved paths and macOS's temp
        # folder is reached through a link (/var is /private/var).
        self.root = Path(tempfile.mkdtemp(prefix=f"raiker-bench-{task.task_id}-")).resolve()
        for name, text in task.files.items():
            (self.root / name).write_text(text, encoding="utf-8")

    def close(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)

    def _path(self, value: Any) -> Path:
        path = (self.root / str(value or "")).resolve()
        if path != self.root and self.root not in path.parents:
            raise ValueError("path is outside the workspace")
        return path

    def run_tests(self) -> tuple[bool, str]:
        proc = subprocess.run(  # noqa: S603 - fixed command, throwaway folder
            [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"],
            cwd=self.root,
            capture_output=True,
            text=True,
            timeout=120,
        )
        return proc.returncode == 0, (proc.stdout + proc.stderr)[-2000:]

    def execute(self, name: str, args: dict[str, Any]) -> str:
        handlers: dict[str, Callable[[dict[str, Any]], str]] = {
            "read_file": lambda a: self._path(a.get("path")).read_text(encoding="utf-8"),
            "write_file": self._write,
            "edit_file": self._edit,
            "list_directory": lambda a: "\n".join(sorted(p.name for p in self.root.iterdir())),
            "grep": self._grep,
            "run_command": self._command,
            "shell": self._command,
            "update_plan": lambda a: "Plan updated.",
        }
        handler = handlers.get(name)
        if handler is None:
            return f"Tool {name} is not available in this workspace."
        try:
            return handler(args)
        except Exception as exc:  # noqa: BLE001 - the model sees the error, as in Raiker
            return f"Error: {exc}"

    def _write(self, args: dict[str, Any]) -> str:
        path = self._path(args.get("path"))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(str(args.get("text", "")), encoding="utf-8")
        return f"Wrote {path.name}."

    def _edit(self, args: dict[str, Any]) -> str:
        path = self._path(args.get("path"))
        text = path.read_text(encoding="utf-8")
        old, new = str(args.get("old_text") or ""), str(args.get("new_text") or "")
        if "insert_line" in args and not old:
            lines = text.splitlines(keepends=True)
            at = max(0, min(int(args["insert_line"]), len(lines)))
            lines.insert(at, new if new.endswith("\n") else new + "\n")
            path.write_text("".join(lines), encoding="utf-8")
            return f"Inserted into {path.name}."
        count = text.count(old) if old else 0
        if count == 0:
            return "Error: old_text was not found."
        if count > 1 and not args.get("replace_all"):
            return "Error: old_text is not unique."
        path.write_text(
            text.replace(old, new) if args.get("replace_all") else text.replace(old, new, 1),
            "utf-8",
        )
        return f"Edited {path.name}."

    def _grep(self, args: dict[str, Any]) -> str:
        query = str(args.get("query") or "")
        hits = []
        for file in sorted(self.root.rglob("*.py")):
            for number, line in enumerate(file.read_text(encoding="utf-8").splitlines(), 1):
                if query and query in line:
                    hits.append(f"{file.relative_to(self.root)}:{number}: {line}")
        return "\n".join(hits) or "No matches."

    def _command(self, args: dict[str, Any]) -> str:
        command = str(args.get("command") or "")
        if "pytest" not in command:
            return "This benchmark workspace only runs the test suite (python -m pytest)."
        passed, output = self.run_tests()
        return f"exit code {0 if passed else 1}\n{output}"


def run_build_task(
    client: httpx.Client, target: Target, task: BuildTask, repeat: int, max_steps: int
) -> Result:
    result = Result(target.label, "build", task.task_id, repeat)
    usage = Usage()
    sandbox = Sandbox(task)
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": task.prompt},
    ]
    try:
        for _ in range(max_steps):
            message = _chat(client, target, messages, usage, tools=_tool_payload(), max_tokens=4096)
            calls = message.get("tool_calls") or []
            if not calls:
                result.trail.append("text")
                break
            messages.append(
                {"role": "assistant", "content": message.get("content") or "", "tool_calls": calls}
            )
            for index, call in enumerate(calls):
                name = call["function"]["name"]
                result.trail.append(name)
                args = _arguments(call)
                output = (
                    "Error: arguments were not valid JSON."
                    if args is None
                    else sandbox.execute(name, args)
                )
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call.get("id") or f"call_{index}",
                        "content": output[:8000],
                    }
                )
        else:
            result.detail = f"stopped after {max_steps} steps"
        passed, output = sandbox.run_tests()
        result.success = passed
        if not passed and not result.detail:
            result.detail = (
                output.strip().splitlines()[-1][:160] if output.strip() else "tests failed"
            )
    except Exception as exc:  # noqa: BLE001
        result.error = f"{type(exc).__name__}: {exc}"[:200]
    finally:
        sandbox.close()
    result.take(usage)
    return result


def _padding(tokens: int) -> list[dict[str, Any]]:
    """Filler turns of roughly ``tokens`` tokens (about four characters a token)."""
    paragraph = (
        "Here is the next part of the build log for the owner's project. Lines are routine: "
        "compiled module, ran linters, all checks green, cached artifacts reused, no action needed. "
    )
    turns: list[dict[str, Any]] = []
    per_turn = paragraph * 20  # about 1,000 tokens
    for index in range(max(1, tokens // 1000)):
        turns.append({"role": "user", "content": f"Log chunk {index + 1}:\n{per_turn}"})
        turns.append({"role": "assistant", "content": "Noted; nothing needs attention."})
    return turns


def run_long_task(client: httpx.Client, target: Target, tokens: int, repeat: int) -> Result:
    result = Result(target.label, "long", f"recall_{tokens // 1000}k", repeat)
    usage = Usage()
    messages = [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": f"Please keep this in mind: {NEEDLE}"},
        {"role": "assistant", "content": "Got it."},
        *_padding(tokens),
        {"role": "user", "content": NEEDLE_QUESTION},
    ]
    try:
        message = _chat(client, target, messages, usage, tools=None, max_tokens=1024)
        answer = str(message.get("content") or "")
        result.success = NEEDLE_ANSWER in answer.lower()
        result.detail = answer.strip()[:120]
    except Exception as exc:  # noqa: BLE001
        result.error = f"{type(exc).__name__}: {exc}"[:200]
    result.take(usage)
    return result


# --------------------------------------------------------------------------- GPU memory


class GpuSampler:
    """Peak GPU memory while a model runs, from ``nvidia-smi``; absent GPUs report ``None``."""

    def __init__(self, interval: float = 1.0) -> None:
        self.interval = interval
        self.peak_mib: int | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def __enter__(self) -> GpuSampler:
        if shutil.which("nvidia-smi"):
            self._thread = threading.Thread(target=self._loop, daemon=True)
            self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                out = subprocess.run(  # noqa: S603, S607
                    ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                    capture_output=True,
                    text=True,
                    timeout=5,
                ).stdout
                used = max(int(v) for v in out.split() if v.strip().isdigit())
                self.peak_mib = max(self.peak_mib or 0, used)
            except Exception:  # noqa: BLE001 - sampling is best effort
                pass
            self._stop.wait(self.interval)


# --------------------------------------------------------------------------- summary


def summarize(results: list[Result], peaks: dict[str, int | None]) -> list[dict[str, Any]]:
    rows = []
    for label in dict.fromkeys(r.label for r in results):
        mine = [r for r in results if r.label == label]
        row: dict[str, Any] = {"model": label}
        for suite in SUITES:
            cell = [r for r in mine if r.suite == suite]
            if cell:
                row[suite] = f"{sum(r.success for r in cell)}/{len(cell)}"
        seconds = sum(r.latency_s for r in mine)
        completion = sum(r.completion_tokens for r in mine)
        row["errors"] = sum(r.error is not None for r in mine)
        row["output_tok_per_s"] = round(completion / seconds, 1) if seconds else None
        row["median_call_latency_s"] = round(
            statistics.median(r.latency_s / max(r.steps, 1) for r in mine), 2
        )
        row["peak_gpu_mib"] = peaks.get(label)
        rows.append(row)
    return rows


def markdown(rows: list[dict[str, Any]]) -> str:
    head = [
        "model",
        *[s for s in SUITES if any(s in r for r in rows)],
        "errors",
        "output_tok_per_s",
        "median_call_latency_s",
        "peak_gpu_mib",
    ]
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for row in rows:
        lines.append(
            "| " + " | ".join("" if row.get(h) is None else str(row.get(h)) for h in head) + " |"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--model",
        action="append",
        type=Target.parse,
        required=True,
        help="label=BASE_URL#model, e.g. qwen=http://localhost:8080/v1#qwen3.5-9b (repeatable)",
    )
    parser.add_argument("--suites", default=",".join(SUITES))
    parser.add_argument("--repeats", type=int, default=2)
    parser.add_argument("--max-steps", type=int, default=12, help="tool-call rounds per Build task")
    parser.add_argument(
        "--long-tokens",
        default="16000,64000",
        help="comma-separated padded session sizes for the long suite",
    )
    parser.add_argument("--timeout", type=float, default=600.0)
    parser.add_argument("--out", default="")
    args = parser.parse_args(argv)
    suites = [s for s in args.suites.split(",") if s in SUITES]
    depths = [int(v) for v in args.long_tokens.split(",") if v.strip()]

    results: list[Result] = []
    peaks: dict[str, int | None] = {}
    with httpx.Client(timeout=args.timeout) as client:
        for target in args.model:
            with GpuSampler() as sampler:
                for repeat in range(args.repeats):
                    if "tools" in suites:
                        results += [run_tool_task(client, target, t, repeat) for t in TOOL_TASKS]
                    if "build" in suites:
                        results += [
                            run_build_task(client, target, t, repeat, args.max_steps)
                            for t in BUILD_TASKS
                        ]
                    if "long" in suites:
                        results += [run_long_task(client, target, d, repeat) for d in depths]
            peaks[target.label] = sampler.peak_mib
            for r in (r for r in results if r.label == target.label):
                print(
                    f"{r.label:10} {r.suite:5} {r.task_id:18} r{r.repeat} {'ok ' if r.success else 'no '}"
                    f"{'>'.join(r.trail)[:50]:50} {r.latency_s:7.1f}s {r.error or r.detail}",
                    flush=True,
                )

    rows = summarize(results, peaks)
    table = markdown(rows)
    print(table)
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(
            json.dumps({"summary": rows, "results": [asdict(r) for r in results]}, indent=2),
            encoding="utf-8",
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
