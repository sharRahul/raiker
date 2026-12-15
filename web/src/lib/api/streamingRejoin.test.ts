import { afterEach, describe, expect, it, vi } from "vitest";
import { streamPrompt } from "./streaming";

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

function sse(events: object[], drop: boolean): Response {
  const encoder = new TextEncoder();
  let sent = false;
  const body = new ReadableStream<Uint8Array>({
    pull(controller) {
      if (!sent) {
        sent = true;
        for (const event of events) controller.enqueue(encoder.encode(`data: ${JSON.stringify(event)}\n\n`));
      } else if (drop) controller.error(new TypeError("network dropped"));
      else controller.close();
    },
  });
  return new Response(body, { status: 200, headers: { "Content-Type": "text/event-stream" } });
}

describe("rejoining a dropped turn", () => {
  it("recovers the exact durable answer once when the replay host has restarted", async () => {
    vi.useFakeTimers();
    const fetchStream = vi.fn<(url: string) => Promise<Response>>()
      .mockResolvedValueOnce(sse([{ kind: "text_delta", text: "partial", session_id: "s1", turn_id: "turn-a" }], false))
      .mockResolvedValueOnce(Response.json({ detail: { reason_code: "live_turn_not_found" } }, { status: 404 }))
      .mockResolvedValueOnce(Response.json({ turns: [
        { session_id: "s1", turn_id: "turn-b", completed_at: "today", summary: "Other answer" },
        { session_id: "s1", turn_id: "turn-a", completed_at: "today", status: "completed", summary: "Saved answer" },
      ] }));
    vi.stubGlobal("fetch", fetchStream);
    const onEvent = vi.fn();
    const done = streamPrompt({ text: "hello" } as never, onEvent);
    await vi.runAllTimersAsync();
    await done;
    const finals = onEvent.mock.calls.map(([event]) => event).filter((event) => event.kind === "final");
    expect(finals).toEqual([expect.objectContaining({ turn_id: "turn-a", response: expect.objectContaining({
      message: "Saved answer",
    }) })]);
    expect(fetchStream.mock.calls).toHaveLength(3);
  });

  it("names the turn it was following, so the host cannot serve a newer one", async () => {
    vi.useFakeTimers();
    const urls: string[] = [];
    vi.stubGlobal("fetch", vi.fn(async (url: string) => {
      urls.push(url);
      if (urls.length === 1) {
        return sse([{ kind: "text_delta", text: "hi", session_id: "s1", turn_id: "turn-a" }], true);
      }
      return sse([{ kind: "final", text: "", response: null, session_id: "s1", turn_id: "turn-a" }], false);
    }));
    const done = streamPrompt({ text: "hello" } as never, () => {});
    await vi.runAllTimersAsync();
    await done;
    expect(urls[1]).toContain("/api/sessions/s1/live-turn?after=1&turn=turn-a");
  });

  it("rejoins clean EOF and keeps trying until replay sends a terminal event", async () => {
    vi.useFakeTimers();
    const text = (delta: string) => ({ kind: "text_delta", text: delta, session_id: "s1", turn_id: "turn-a" });
    const fetchStream = vi.fn<(url: string) => Promise<Response>>()
      .mockResolvedValueOnce(sse([text("partial")], false))
      .mockResolvedValueOnce(sse([text("continued")], false))
      .mockResolvedValueOnce(sse([{ ...text(""), kind: "final" }], false));
    vi.stubGlobal("fetch", fetchStream);
    const done = streamPrompt({ text: "hello" } as never, () => {});
    await vi.runAllTimersAsync();
    await done;
    expect(fetchStream.mock.calls.map(([url]) => url)).toEqual([
      expect.stringContaining("/api/prompts/stream"),
      expect.stringContaining("/live-turn?after=1&turn=turn-a"),
      expect.stringContaining("/live-turn?after=2&turn=turn-a"),
    ]);
  });
});
