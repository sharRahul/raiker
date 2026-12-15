/**
 * One change feed per tab for the pages that watch records move.
 *
 * Goals polled every 5 s and Tasks every 15 s, so a task could read "queued"
 * for up to 15 s after it started and an idle page re-read lists that had not
 * changed. `/api/live/changes` says which topic moved within about a second;
 * a page re-reads only that topic. One connection serves every subscriber in
 * the tab, and it is closed when the last one leaves.
 *
 * When the feed cannot be held open (an older host, a proxy that buffers, a
 * dropped line) subscribers are told `live === false` and keep their own
 * polling, at a slower pace, as the fallback.
 */
import { authHeaders, instancePath } from "./api/core";

export type LiveTopic = "tasks" | "goals" | "routines";

type Listener = (topic: LiveTopic) => void;

// A module-level registry, not reactive state: nothing renders from it.
// eslint-disable-next-line svelte/prefer-svelte-reactivity
const listeners = new Map<LiveTopic, Set<Listener>>();
/** The topic list the open request was made with. */
let subscribed = "";
let controller: AbortController | null = null;
let retryTimer: ReturnType<typeof setTimeout> | null = null;
let failures = 0;
// The host sends a keepalive every 15 seconds when no topic changes.
const FEED_IDLE_MS = 45_000;

/** Whether the feed is connected right now; pages poll only while it is not. */
export const liveFeed = $state({ live: false });

/**
 * Call `onchange` whenever `topic` moves. Returns the unsubscribe function,
 * suitable as an `$effect` / `onMount` cleanup.
 */
export function watchTopic(topic: LiveTopic, onchange: Listener): () => void {
  let set = listeners.get(topic);
  if (set === undefined) {
    // eslint-disable-next-line svelte/prefer-svelte-reactivity
    set = new Set();
    listeners.set(topic, set);
  }
  set.add(onchange);
  resubscribe();
  return () => {
    set.delete(onchange);
    if ([...listeners.values()].every((each) => each.size === 0)) disconnect();
    else resubscribe();
  };
}

function topics(): string {
  return [...listeners.entries()]
    .filter(([, set]) => set.size > 0)
    .map(([topic]) => topic)
    .join(",");
}

/**
 * Open the feed, or reopen it when the topic set changed: the server filters by
 * the topics named when the request was made, so a topic added to an open
 * request would otherwise never arrive — and while the feed reads as live,
 * pages do not fall back to polling for it.
 */
function resubscribe(): void {
  if (controller !== null && subscribed !== topics()) {
    disconnect();
  }
  connect();
}

function connect(): void {
  if (controller !== null || typeof fetch !== "function" || typeof ReadableStream === "undefined") return;
  if (retryTimer !== null) {
    clearTimeout(retryTimer);
    retryTimer = null;
  }
  const own = new AbortController();
  controller = own;
  subscribed = topics();
  void follow(own).finally(() => {
    if (controller !== own) return;
    controller = null;
    liveFeed.live = false;
    if (topics() === "") return;
    // Back off on repeated failures, so a host without the feed is asked rarely.
    failures += 1;
    retryTimer = setTimeout(connect, Math.min(60_000, 1000 * 2 ** Math.min(failures, 6)));
  });
}

function disconnect(): void {
  controller?.abort();
  controller = null;
  liveFeed.live = false;
  if (retryTimer !== null) clearTimeout(retryTimer);
  retryTimer = null;
}

async function follow(own: AbortController): Promise<void> {
  let cancelRead: (() => void) | undefined;
  let timeout: ReturnType<typeof setTimeout> | undefined;
  function armTimeout() {
    clearTimeout(timeout);
    timeout = setTimeout(() => {
      if (controller !== own) return;
      liveFeed.live = false;
      own.abort();
      cancelRead?.();
    }, FEED_IDLE_MS);
  }
  armTimeout();
  try {
    const resp = await fetch(instancePath(`/api/live/changes?topics=${encodeURIComponent(subscribed)}`), {
      method: "GET",
      headers: authHeaders(new Headers(), "GET"),
      credentials: "same-origin",
      signal: own.signal,
    });
    if (!resp.ok || resp.body === null || own.signal.aborted) return;
    const reader = resp.body.getReader();
    cancelRead = () => { void reader.cancel().catch(() => {}); };
    const decoder = new TextDecoder();
    let buffer = "";
    try {
      for (;;) {
        const { done, value } = await reader.read();
        if (done || controller !== own) return;
        buffer += decoder.decode(value, { stream: true });
        let sep = buffer.indexOf("\n\n");
        while (sep !== -1 && controller === own) {
          armTimeout();
          handle(buffer.slice(0, sep));
          buffer = buffer.slice(sep + 2);
          sep = buffer.indexOf("\n\n");
        }
      }
    } finally {
      reader.releaseLock();
    }
  } catch {
    /* A dropped or refused feed: the caller's finally schedules a retry. */
  } finally {
    clearTimeout(timeout);
  }
}

function handle(chunk: string): void {
  let name = "message";
  const data: string[] = [];
  for (const line of chunk.split("\n")) {
    if (line.startsWith("event:")) name = line.slice(6).trim();
    else if (line.startsWith("data:")) data.push(line.slice(5).trimStart());
  }
  if (name === "hello") {
    failures = 0;
    liveFeed.live = true;
    // The server starts a fresh baseline on each connection. Refresh to cover
    // changes between the page's initial read and hello, or while disconnected.
    for (const [topic, subscribers] of listeners) {
      for (const listener of subscribers) listener(topic);
    }
    return;
  }
  if (name !== "change" || data.length === 0) return;
  try {
    const topic = (JSON.parse(data.join("\n")) as { topic?: string }).topic as LiveTopic | undefined;
    if (topic === undefined) return;
    for (const listener of listeners.get(topic) ?? []) listener(topic);
  } catch {
    /* Not a change we can read. */
  }
}

/** For tests: drop the connection and every subscriber. */
export function resetLiveTopics(): void {
  disconnect();
  listeners.clear();
  failures = 0;
}
