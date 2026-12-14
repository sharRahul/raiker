import { afterEach, describe, expect, it, vi } from "vitest";
import { resetLiveTopics, watchTopic } from "./liveTopics.svelte";

afterEach(() => {
  resetLiveTopics();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

describe("live topics", () => {
  it("reopens the feed when a second topic is watched, so the server sends both", () => {
    const urls: string[] = [];
    vi.stubGlobal("fetch", vi.fn((url: string, init: RequestInit) => {
      urls.push(url);
      return new Promise((_resolve, reject) => init.signal?.addEventListener("abort", () => reject(new Error("aborted"))));
    }));
    watchTopic("tasks", () => {});
    watchTopic("routines", () => {});
    expect(urls).toHaveLength(2);
    expect(decodeURIComponent(urls[1] as string)).toContain("topics=tasks,routines");
  });

  it("does not reopen for another listener on a topic already asked for", () => {
    const fetchMock = vi.fn((_url: string, init: RequestInit) =>
      new Promise((_resolve, reject) => init.signal?.addEventListener("abort", () => reject(new Error("aborted")))));
    vi.stubGlobal("fetch", fetchMock);
    watchTopic("tasks", () => {});
    watchTopic("tasks", () => {});
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("refreshes subscribers when a reconnect starts with a new baseline", async () => {
    vi.useFakeTimers();
    let feed: ReadableStreamDefaultController<Uint8Array> | undefined;
    const fetchMock = vi.fn(async () => new Response(new ReadableStream<Uint8Array>({
      start(controller) { feed = controller; },
    })));
    vi.stubGlobal("fetch", fetchMock);
    const changed = vi.fn();
    watchTopic("tasks", changed);
    function hello(version: string) {
      feed?.enqueue(new TextEncoder().encode(`event: hello\ndata: {"versions":{"tasks":"${version}"}}\n\n`));
    }
    hello("before");
    await vi.advanceTimersByTimeAsync(0);
    expect(changed).toHaveBeenCalledTimes(1);
    feed?.close();
    await vi.advanceTimersByTimeAsync(2000);
    expect(fetchMock).toHaveBeenCalledTimes(2);
    hello("after");
    await vi.advanceTimersByTimeAsync(0);
    expect(changed.mock.calls).toEqual([["tasks"], ["tasks"]]);
    feed?.close();
  });
});
