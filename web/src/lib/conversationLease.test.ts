import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

/** Windows, as copies of the module joined by a pretend BroadcastChannel. */
class FakeChannel {
  static open: FakeChannel[] = [];
  private listeners: ((event: MessageEvent) => void)[] = [];
  constructor() {
    FakeChannel.open.push(this);
  }
  addEventListener(_type: string, listener: (event: MessageEvent) => void) {
    this.listeners.push(listener);
  }
  removeEventListener(_type: string, listener: (event: MessageEvent) => void) {
    this.listeners = this.listeners.filter((candidate) => candidate !== listener);
  }
  postMessage(data: unknown) {
    for (const other of FakeChannel.open) {
      if (other === this) continue;
      for (const listener of other.listeners) listener({ data } as MessageEvent);
    }
  }
}

async function aWindow() {
  vi.resetModules();
  const { ConversationLease } = await import("./conversationLease.svelte");
  return new ConversationLease();
}

const settle = () => vi.advanceTimersByTime(1000);

describe("ConversationLease", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => {
    FakeChannel.open = [];
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it("lets the first window send and the second read along until it takes over", async () => {
    vi.stubGlobal("BroadcastChannel", FakeChannel);
    const first = await aWindow();
    const second = await aWindow();
    first.watch("s1");
    settle();
    second.watch("s1");
    settle();
    expect(first.held).toBe(true);
    expect(second.held).toBe(false);

    second.take();
    expect(second.held).toBe(true);
    expect(first.held).toBe(false);
  });

  it("two windows opening at once agree on exactly one sender", async () => {
    vi.stubGlobal("BroadcastChannel", FakeChannel);
    const a = await aWindow();
    const b = await aWindow();
    a.watch("s1");
    b.watch("s1");
    settle();
    expect([a.held, b.held].filter(Boolean)).toHaveLength(1);
  });

  it("hands sending to exactly one of three waiting windows when the sender leaves", async () => {
    vi.stubGlobal("BroadcastChannel", FakeChannel);
    const holder = await aWindow();
    holder.watch("s1");
    settle();
    const waiters = [await aWindow(), await aWindow(), await aWindow()];
    for (const waiter of waiters) waiter.watch("s1");
    settle();
    expect(waiters.every((w) => !w.held)).toBe(true);

    holder.watch("s2");
    settle();
    expect(waiters.filter((w) => w.held)).toHaveLength(1);
    expect(holder.held).toBe(true);
  });

  it("recovers when the window chosen to take over has itself vanished", async () => {
    vi.stubGlobal("BroadcastChannel", FakeChannel);
    const holder = await aWindow();
    holder.watch("s1");
    settle();
    const a = await aWindow();
    const b = await aWindow();
    a.watch("s1");
    b.watch("s1");
    settle();
    // Both waiters disappear from the channel's point of view except one,
    // which never heard the other leave: it still takes after the fallback.
    const [chA, chB] = FakeChannel.open.slice(-2);
    FakeChannel.open = FakeChannel.open.filter((c) => c !== chA);
    holder.dispose();
    settle();
    void chB;
    expect(b.held || a.held).toBe(true);
  });

  it("different conversations never wait on each other", async () => {
    vi.stubGlobal("BroadcastChannel", FakeChannel);
    const first = await aWindow();
    const second = await aWindow();
    first.watch("s1");
    second.watch("s2");
    settle();
    expect(first.held && second.held).toBe(true);
  });

  it("sends as before where windows cannot talk to each other", async () => {
    vi.stubGlobal("BroadcastChannel", undefined);
    const lease = await aWindow();
    lease.watch("s1");
    expect(lease.held).toBe(true);
  });
  it("takes over from a holder window that died without releasing", async () => {
    vi.stubGlobal("BroadcastChannel", FakeChannel);
    const first = await aWindow();
    const dead = FakeChannel.open[0];
    const second = await aWindow();
    first.watch("s1");
    settle();
    second.watch("s1");
    settle();
    expect(second.held).toBe(false);

    // The holder's process is gone: it sends nothing more, not even release.
    dead.postMessage = () => {};
    vi.advanceTimersByTime(10_000);
    expect(second.held).toBe(true);
  });

  it("keeps a live holder's lease while it beats", async () => {
    vi.stubGlobal("BroadcastChannel", FakeChannel);
    const first = await aWindow();
    const second = await aWindow();
    first.watch("s1");
    settle();
    second.watch("s1");
    vi.advanceTimersByTime(30_000);
    expect(first.held).toBe(true);
    expect(second.held).toBe(false);
  });
});
