# Recovery verification

| Boundary | Failure this check catches | Evidence |
| --- | --- | --- |
| Turn replay | Missing replay history can strand a partial answer or attach a later answer to the wrong row. | Retry names the original turn and cursor. An impossible cursor returns a conflict. If replay disappears, a completed saved turn is accepted only when both identifiers match. A capped replay reports missing activity and still sends the full terminal response when available. |
| Turn persistence | A process can die after acknowledging one write and before committing its next transaction. | The crash suite kills a separate writer with an open transaction. A fresh store reads the committed answer and rolls back the later edit. This tests process death. Power loss requires separate testing. |
| Scheduled claims | Two schedulers can see the same due task. | Two independent processes contend on the same SQLite workspace. One receives the task with generation one. |
| Outbound delivery | The receiver may have accepted a message before Raiker recorded success. | A fake receiver flushes the idempotency key to disk before the sender is killed. Boot recovery records one reviewable unknown outcome and sends nothing again. Exactly-once delivery at the provider depends on the receiver. |
| Browser integration | Page fixtures can pass while the API, sign-in, or persistence cannot serve the built app. | A disposable loopback host passes its health check. The browser signs in, saves a note, reconnects, subscribes to live changes, and reads the note after signing in from a fresh context. |

Run the checks from the repository root after installing Python and web development dependencies.

```sh
python -m pytest -q tests/test_turn_replay.py tests/test_crash_conformance.py
npm --prefix web run build
npm --prefix web exec -- playwright install chromium
python scripts/live_browser_smoke.py
```

The launcher uses an ephemeral port, prints the host log on failure, and stops the host before deleting the workspace. Hosted-model scenarios and packaged Electron checks use separate test projects.

Run `python scripts/bench_turn_replay.py` for a 100,000-event sample at the start and the end of the replay cursor. It reports median server serialization time, frame count, wire size, and peak traced allocations during serialization. Use the same machine for comparisons. Browser rendering and the memory already occupied by the replay buffer are outside this measurement.
