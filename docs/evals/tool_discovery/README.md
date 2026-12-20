# Tool discovery benchmark: local 9B models

`scripts/bench_tool_discovery.py` sends the same seven tasks to local
OpenAI-compatible endpoints under the three tool projections Raiker produces:

| Arm | What the request carries |
|---|---|
| `full` | Every model-exposed schema (`project_specs(defer=False)`) |
| `core` | The default core set, with the `tool_search` index listing deferred tools and their one-line descriptions |
| `compact` | The small-window core, with deferred tools named in the index without descriptions (FIXED-1436) |

A run ends at the first tool call other than `tool_search`, at a text answer,
or after three steps. `tool_search` gets the real `search_tools` result, and
any tools it matches are revealed for the rest of the run. No tool is executed.

```powershell
python -m scripts.bench_tool_discovery --repeats 2 --out docs/evals/tool_discovery/results-2026-12-14.json
```

## Results (2026-12-14, temperature 0, 2 repeats, 14 runs per cell)

| Endpoint / model | Arm | Expected tool | Structured clarify | Text clarify | Searches | Mean prompt tokens | Median latency |
|---|---|---|---|---|---|---|---|
| Ollama `qwen3.5:9b` | full | 8/14 | 0/4 | 4/4 | 0 | 10,883 | 2.06 s |
| | core | 8/14 | 0/4 | 2/4 | 0 | 6,907 | 2.31 s |
| | compact | 8/14 | 2/4 | 2/4 | 4 | 5,019 | 4.06 s |
| LM Studio `qwen/qwen3.5-9b` | full | 6/14 | 0/4 | 4/4 | 2 | 12,693 | 1.23 s |
| | core | 4/14 | 0/4 | 2/4 | 2 | 8,284 | 1.40 s |
| | compact | 6/14 | 2/4 | 2/4 | 4 | 5,004 | 3.46 s |

Per-run trails are in `results-2026-12-14.json`.

## Findings

- **Deferral costs fewer tokens.** Compared with `full`, the `core` arm cuts
  prompt tokens by 35–37% and `compact` by 54–61%, for the same model.
- **Tool selection holds on Ollama but drops on LM Studio.** Ollama chose the
  expected tool equally often in all three arms. LM Studio's `core` arm chose
  it in 4/14 runs, compared with 6/14 for `full`. This is a small sample, but it
  is the one cell that gets worse.
- **Models often call deferred tools directly without searching first.** With
  the `core` index, the model often called `git_log` or `outlook_read` without a
  `tool_search` call first. Raiker's validator accepts this, so the index works
  as discovery even when no search happens.
- **No arm used structured clarification reliably.** No 9B run used
  `ask_owner_question` in `full` or `core`. Clarification happened in plain text
  instead: 4/4 in `full`, falling to 2/4 under deferral. `compact` reached 2/4
  structured runs but used `memory_search` and `note_search` on the others.
  **Recommendation:** keep `ask_owner_question` in every core set, and do not
  defer further on the strength of token savings alone.
- **`compact` is slower.** Extra search round-trips roughly double median
  latency.

## Limits

This run covers one model family (Qwen 3.5 9B) on two runtimes, with seven tasks
and two repeats at temperature 0. It measures tool *selection*, not task
completion. Hosted models and larger local models have not been measured yet.
