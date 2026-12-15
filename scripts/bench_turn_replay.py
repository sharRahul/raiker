# SPDX-License-Identifier: Apache-2.0
"""Measure server replay serialization for a long, capped turn."""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import time
import tracemalloc

from raiker.api.routes_prompts import _sse
from raiker.contracts.streaming import FINAL, TEXT_DELTA, StreamEvent
from raiker.gateway.turn_replay import ReplayTurn


async def _measure(turn: ReplayTurn, after: int) -> dict[str, int]:
    frames = size = finals = 0
    async for _, event in turn.follow(after):
        size += len(_sse(event, session_id=turn.session_id, turn_id=turn.turn_id).encode())
        frames += 1
        finals += event.kind == FINAL
    if finals != 1:
        raise RuntimeError("Replay must contain exactly one final frame")
    return {"frames": frames, "bytes": size}


async def _run(events: int, samples: int) -> None:
    turn = ReplayTurn("bench-session", "bench-turn")
    for index in range(events):
        turn.add(StreamEvent(kind=TEXT_DELTA, text=f"chunk {index}"))
    turn.add(StreamEvent(kind=FINAL, text=""))
    turn.close()
    for after in (0, events):
        timings = []
        for _ in range(samples):
            start = time.perf_counter()
            await _measure(turn, after)
            timings.append((time.perf_counter() - start) * 1000)
        tracemalloc.start()
        try:
            counters = await _measure(turn, after)
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        print(json.dumps({
            "produced_events": events, "dropped_events": turn.dropped, "cursor": after,
            "median_ms": round(statistics.median(timings), 3), "peak_serialization_bytes": peak, **counters,
        }))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--events", type=int, default=100_000)
    parser.add_argument("--samples", type=int, default=5)
    args = parser.parse_args()
    if args.events < 1 or args.samples < 1:
        parser.error("events and samples must be positive")
    asyncio.run(_run(args.events, args.samples))
