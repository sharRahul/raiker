# Local model benchmark: choosing an all-day model for a 16 GB GPU

`scripts/bench_local_models.py` runs the same tasks against candidate local
models, each served behind an OpenAI-compatible endpoint, with Raiker's real
tool schemas (the default `core` projection). It answers one question: which
model should Raiker run all day on a single 16 GB GPU?

| Suite | What it checks | Pass means |
|---|---|---|
| `tools` | Ten single-turn requests (read, search, git, tests, write, task, web, memory, two ambiguous ones) | The expected tool is called with every required argument; ambiguous requests use `ask_owner_question` |
| `build` | Three small Build tasks in a throwaway folder: an off-by-one, a new function, a bug across two files | The task's tests pass after the model stops |
| `long` | A fact planted at the start of a padded session (16K and 64K tokens by default) | The model recalls it at the end |

Per model it also reports output tokens per second, median latency per call
and, where `nvidia-smi` is available, peak GPU memory during the run.

In the `build` suite, `read_file`, `write_file`, `edit_file`,
`list_directory` and `grep` run inside the throwaway folder, and
`run_command` runs only `python -m pytest` there. Paths outside the folder are
refused and no other tool runs.

## Candidates

From the model cards (read 2026-12-18):

| Model | Hugging Face | Shape | License | Context | 4-bit size |
|---|---|---|---|---|---|
| Qwen3.5 9B | `Qwen/Qwen3.5-9B` | 9B, hybrid Gated DeltaNet + MoE, text and images | Apache 2.0 | 262K | about 6 GB |
| Mellum2.1 Thinking | `JetBrains/Mellum2.1-12B-A2.5B-Thinking` | MoE, 12B total, 2.5B active, text | Apache 2.0 | 131K | about 8 GB |
| Gemma 4 12B | `google/gemma-4-12B-it` | Dense 12B, text, image, audio, video | Apache 2.0 | 256K | about 7 GB |

## Running it

Serve one model per port, then point the harness at each. For example with
llama.cpp:

```bash
llama-server -hf unsloth/Qwen3.5-9B-GGUF:Q4_K_M --jinja -c 131072 --port 8080
llama-server -hf JetBrains/Mellum2.1-12B-A2.5B-Thinking-GGUF:Q4_K_M --jinja -c 131072 --port 8081

python -m scripts.bench_local_models \
    --model qwen=http://localhost:8080/v1#qwen3.5-9b \
    --model mellum=http://localhost:8081/v1#mellum2.1 \
    --repeats 2 --out docs/evals/local_models/results.json
```

On a 16 GB GPU, run one server at a time so the memory reading belongs to one
model: start it, run the harness with that model's `--model`, stop it, then
start the next. Use `--suites tools,build` for a quick pass and
`--long-tokens 16000,64000,120000` to test deeper context.

Results print as a Markdown table, and `--out` writes every run's tool trail.
Record results here with the date, hardware, quantization and context size
used.

## Results

None yet: the harness needs a machine with a GPU and the models served.
