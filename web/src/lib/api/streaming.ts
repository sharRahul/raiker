// Server-sent event streams: a governed turn, and its continuation after an
// approval. A POST read incrementally, since an EventSource can send neither
// the bearer token nor a body (OPT-02).
import type {
  PromptRequestBody,
  StreamEvent,
} from "../apiTypes";
import { ApiError, authHeaders, instancePath, reasonCodeFrom, request } from "./core";
import type { SessionDetail } from "../apiTypes";
import { parkedByTurn, restoredTurnCore } from "../conversationRestore";

/**
 * Stream a governed turn over SSE (POST /api/prompts/stream). The turn is created by the
 * stream from the prompt body, so this is a POST that reads the response body incrementally
 * rather than an EventSource (which can't send the bearer token or a request body).
 *
 * `onEvent` is invoked for each parsed `StreamEvent`; the promise resolves once the stream
 * closes (the final event carries the complete AgentResponse). Tool execution still flows
 * through the governed broker/policy/approval path — this only observes the turn.
 */
export async function streamPrompt(
  body: PromptRequestBody,
  onEvent: (event: StreamEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  return streamSse(
    "/api/prompts/stream",
    JSON.stringify(body),
    onEvent,
    signal,
  );
}

/**
 * Stream the continuation of a turn that was parked for an approval (B2).
 *
 * Resolving an approval closes the tool call the model was waiting on, so the
 * *same* turn can pick up from where it stopped instead of the owner re-prompting
 * and the model losing its working state. Same governed path as an ordinary
 * turn — this only surfaces the continuation as it happens.
 */
export async function streamResumeAfterApproval(
  approvalId: string,
  onEvent: (event: StreamEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  return streamSse(
    `/api/approvals/${encodeURIComponent(approvalId)}/resume/stream`,
    null,
    onEvent,
    signal,
  );
}

/** RU-14 — resume a turn the owner paused, streaming its continuation. */
export async function streamResumePausedTurn(
  pauseId: string,
  onEvent: (event: StreamEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  return streamSse(`/api/paused-turns/${encodeURIComponent(pauseId)}/resume/stream`, null, onEvent, signal);
}

/**
 * Rejoin a turn that is still running in a conversation — for a page that
 * reloaded, or a window that opened, while the answer was being written. The
 * server replays the turn's events from `after` and then follows it live.
 * Rejects with a 404 `ApiError` when nothing is running, which callers treat
 * as "just show the saved history".
 */
export async function followLiveTurn(
  sessionId: string,
  onEvent: (event: StreamEvent) => void,
  signal?: AbortSignal,
  after = 0,
  turnId?: string,
): Promise<void> {
  const query = new URLSearchParams({ after: String(after) });
  if (turnId) query.set("turn", turnId);
  return streamSse(
    `/api/sessions/${encodeURIComponent(sessionId)}/live-turn?${query}`,
    null,
    onEvent,
    signal,
    "GET",
  );
}

/** Pending deliveries from every open stream, so a boundary can paint them first. */
const pendingFlushes = new Set<() => void>();

/**
 * Deliver every event still waiting for its frame, on every open stream. A
 * steer, stop or answer boundary calls this before it seals the live turn, so
 * text the owner was already sent never lands on the far side of the boundary.
 */
export function flushStreamEvents(): void {
  for (const flush of [...pendingFlushes]) flush();
}

/** The smallest gap between two paints of one stream (ms); longer while hidden. */
const FRAME_FLOOR_MS = 32;
const HIDDEN_FLOOR_MS = 250;

/**
 * Hand events to `onEvent` at most once per animation frame. A provider sends
 * dozens of small chunks a second; each used to be its own render, its own
 * markdown pass and its own scroll. Batched, a frame's worth arrive together
 * and the view renders once. Terminal events (final, error) and anything when
 * the page has no animation frames flush immediately, keeping order.
 */
function frameBatcher(onEvent: (event: StreamEvent) => void): {
  push: (event: StreamEvent) => void;
  flush: () => void;
  close: () => void;
} {
  let queue: StreamEvent[] = [];
  let scheduled = false;
  let lastFlush = 0;
  const raf = typeof requestAnimationFrame === "function" ? requestAnimationFrame : null;
  const flush = () => {
    scheduled = false;
    if (queue.length === 0) return;
    const batch = queue;
    queue = [];
    lastFlush = now();
    for (const event of batch) onEvent(event);
  };
  const schedule = () => {
    if (scheduled) return;
    scheduled = true;
    const hidden = typeof document !== "undefined" && document.visibilityState === "hidden";
    const floor = hidden ? HIDDEN_FLOOR_MS : FRAME_FLOOR_MS;
    const wait = Math.max(0, floor - (now() - lastFlush));
    const paint = () => (raf !== null && !hidden ? raf(() => scheduled && flush()) : scheduled && flush());
    if (wait > 0) setTimeout(paint, wait);
    else paint();
  };
  pendingFlushes.add(flush);
  return {
    push(event) {
      queue.push(event);
      if (raf === null || event.kind === "final" || event.kind === "error") flush();
      else schedule();
    },
    flush,
    close() {
      flush();
      pendingFlushes.delete(flush);
    },
  };
}

function now(): number {
  return typeof performance !== "undefined" ? performance.now() : Date.now();
}

/** Attempts to rejoin a stream whose connection dropped mid-turn, and their spacing. */
const RECONNECT_DELAYS_MS = [500, 1000, 2000, 4000];

async function streamSse(
  path: string,
  body: string | null,
  onEvent: (event: StreamEvent) => void,
  signal?: AbortSignal,
  method: "GET" | "POST" = "POST",
): Promise<void> {
  const batch = frameBatcher(onEvent);
  // Where a dropped connection picks up: the conversation the turn belongs
  // to, how many of its replayable events arrived, and whether it finished.
  let session: string | null = null;
  // The turn this stream is for. A rejoin names it, so the host refuses rather
  // than serving whichever turn the conversation is running by then.
  let turn: string | null = path.includes("/live-turn?") ? new URL(path, "http://x").searchParams.get("turn") : null;
  let received = path.includes("/live-turn?after=") ? Number(new URL(path, "http://x").searchParams.get("after") ?? 0) : 0;
  let finished = false;
  const track = (event: StreamEvent) => {
    if (finished) return;
    if (typeof event.session_id === "string" && event.session_id !== "") session = event.session_id;
    if (turn === null && typeof event.turn_id === "string" && event.turn_id !== "") turn = event.turn_id;
    if (event.kind === "final" || event.kind === "error") finished = true;
    else if (!(event.kind === "lifecycle" && event.event_type === "replay_gap")) received += 1;
    batch.push(event);
  };
  try {
    try {
      await readSse(path, body, track, signal, method);
      if (!finished && !signal?.aborted) throw new Error("The turn stream closed before its final event.");
    } catch (error) {
      // A refusal (an HTTP status) is an answer, not a dropped line; only a
      // broken connection on a turn that had started is worth rejoining.
      if (error instanceof ApiError || signal?.aborted || session === null || turn === null) throw error;
      if (finished || await rejoin(session, turn, () => received, () => finished, track, batch.push, signal)) return;
      if (!signal?.aborted && await recoverSavedTurn(session, turn, track, signal)) return;
      throw error;
    }
  } finally {
    batch.close();
  }
}

async function recoverSavedTurn(
  session: string,
  turn: string,
  track: (event: StreamEvent) => void,
  signal?: AbortSignal,
): Promise<boolean> {
  let detail: SessionDetail;
  try {
    detail = await request<SessionDetail>(`/api/sessions/${encodeURIComponent(session)}`, {
      signal: signal ? AbortSignal.any([signal, AbortSignal.timeout(10_000)]) : AbortSignal.timeout(10_000),
    });
  } catch {
    return false;
  }
  const saved = detail?.turns?.find((row) => row.turn_id === turn && row.session_id === session);
  if (signal?.aborted || !saved?.completed_at) return false;
  const { response } = restoredTurnCore(saved, session, parkedByTurn(detail).get(turn));
  track({ kind: "final", text: "", event_type: "", payload: {}, session_id: session, turn_id: turn, response });
  return true;
}

/**
 * Follow a dropped turn again from the last event that arrived (the journal
 * pattern: a cursor, then appends). Says so in the transcript while it tries,
 * through a lifecycle event the turn's status line reads. Resolves true once
 * the turn was followed to its end; false when the turn is gone (the caller's
 * saved-history path then stands).
 */
async function rejoin(
  session: string,
  turn: string,
  received: () => number,
  finished: () => boolean,
  track: (event: StreamEvent) => void,
  announce: (event: StreamEvent) => void,
  signal?: AbortSignal,
): Promise<boolean> {
  for (const [attempt, delay] of RECONNECT_DELAYS_MS.entries()) {
    announce({
      kind: "lifecycle",
      text: "",
      event_type: "stream_reconnecting",
      payload: { attempt: attempt + 1 },
      response: null,
      session_id: session,
    });
    await new Promise((resolve) => setTimeout(resolve, delay));
    if (signal?.aborted) return false;
    try {
      await readSse(
        `/api/sessions/${encodeURIComponent(session)}/live-turn?after=${received()}&turn=${encodeURIComponent(turn)}`,
        null,
        track,
        signal,
        "GET",
      );
      if (finished()) return true;
    } catch (error) {
      if (finished()) return true;
      if (error instanceof ApiError || signal?.aborted) return false;
    }
  }
  return false;
}

async function readSse(
  path: string,
  body: string | null,
  onEvent: (event: StreamEvent) => void,
  signal: AbortSignal | undefined,
  method: "GET" | "POST",
): Promise<void> {
  const headers = authHeaders(new Headers({ "Content-Type": "application/json" }), method);
  // Streaming routes go through `instancePath` like every other call, so a
  // dashboard served under /instances/<name> streams from its own instance
  // rather than the default workspace.
  const url = instancePath(path);
  const resp = await fetch(url, {
    method,
    headers,
    credentials: "same-origin",
    ...(body === null ? {} : { body }),
    signal,
  });
  if (!resp.ok || resp.body === null) {
    // BUG-196 — a refused stream carries the same `reason_code` a refused plain
    // request does. Dropping it here is what made a lost resume race read as
    // "The turn could not continue (409)" underneath a turn that had in fact
    // completed: the surface had a status number and no way to tell why.
    let reasonCode: string | null = null;
    if (!resp.ok) {
      try {
        reasonCode = reasonCodeFrom(await resp.json());
      } catch {
        /* Non-JSON error response */
      }
    }
    throw new ApiError(
      resp.status,
      reasonCode,
      `Stream failed: ${resp.status} ${url}`,
    );
  }
  const reader = resp.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      buffer = drainSseBuffer(buffer, onEvent);
    }
  } finally {
    reader.releaseLock();
  }
  // Flush any trailing event that wasn't terminated by a blank line.
  drainSseBuffer(buffer + "\n\n", onEvent);
}

/** Parse complete `data:` SSE records out of `buffer`, returning the unconsumed remainder. */
function drainSseBuffer(
  buffer: string,
  onEvent: (event: StreamEvent) => void,
): string {
  let rest = buffer;
  let sep = rest.indexOf("\n\n");
  while (sep !== -1) {
    const chunk = rest.slice(0, sep);
    rest = rest.slice(sep + 2);
    const event = parseSseChunk(chunk);
    if (event !== null) onEvent(event);
    sep = rest.indexOf("\n\n");
  }
  return rest;
}

function parseSseChunk(chunk: string): StreamEvent | null {
  const data = chunk
    .split("\n")
    .filter((line) => line.startsWith("data:"))
    .map((line) => line.slice(5).trimStart())
    .join("\n");
  if (data === "") return null;
  try {
    return JSON.parse(data) as StreamEvent;
  } catch {
    return null;
  }
}
