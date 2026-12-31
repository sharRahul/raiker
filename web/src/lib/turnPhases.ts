// Maps the lifecycle event_types streamed by the runtime (raiker/runtime/orchestrator.py,
// surfaced via StreamEvent) into the four governed turn phases shown in the timeline:
// gather → plan → act → verify.
import type { StreamEvent } from "./apiTypes";

export type PhaseId = "gather" | "plan" | "act" | "verify";

export const PHASE_ORDER: readonly PhaseId[] = ["gather", "plan", "act", "verify"];

export const PHASE_LABELS: Record<PhaseId, string> = {
  gather: "Gather",
  plan: "Plan",
  act: "Act",
  verify: "Verify",
};

// event_type → phase. Only events the runtime actually streams (via Orchestrator._event)
// appear here; durable-only events (e.g. policy_decision written by the broker) are not streamed.
const EVENT_PHASE: Record<string, PhaseId> = {
  prompt_normalised: "gather",
  intent_classified: "gather",
  risk_classified: "gather",
  context_gathered: "gather",
  plan_created: "plan",
  plan_skipped: "plan",
  // B6 — the agent's own checklist. It belongs in the plan phase whether it was
  // written this turn or carried in from the last one.
  agent_plan_updated: "plan",
  agent_plan_replayed: "plan",
  model_request_started: "act",
  model_request_completed: "act",
  model_request_failed: "act",
  // DEC-08 step 6 — the turn moved to another model, and why.
  model_request_retried: "act",
  // FIXED-1706 — a reply that had begun repeating itself was closed.
  model_reply_stopped: "act",
  model_request_stopped: "act",
  model_fallback_engaged: "act",
  model_tool_call_rejected: "act",
  model_tool_calls_dropped: "act",
  // ADD-02 — calls held behind an approval boundary. Still the act phase: they
  // are work this turn will do, not work it abandoned.
  model_tool_calls_queued: "act",
  // BUG-52 — one call of a batch policy refused while the rest carried on. The
  // turn no longer ends on it, so this is the only thing in the transcript that
  // says the call was asked for and refused.
  model_tool_call_refused: "act",
  // B7 — a delegated read-only investigation. Metadata only: the findings go to
  // the model, never to the transcript.
  subagent_completed: "act",
  // C6 — the material this turn read, ledgered so the answer can name it. The
  // Sources strip under the answer is the surface; this line is the governance
  // record that the ledger was written and how much went into it.
  turn_sources_recorded: "act",
  verification_started: "verify",
  verification_completed: "verify",
};

export function phaseForEvent(eventType: string): PhaseId | null {
  return EVENT_PHASE[eventType] ?? null;
}

export interface PhaseRow {
  phase: PhaseId;
  label: string;
  events: StreamEvent[];
}

/** Group streamed lifecycle events into ordered phase rows (empty phases are omitted). */
export function groupPhases(events: StreamEvent[]): PhaseRow[] {
  const byPhase = new Map<PhaseId, StreamEvent[]>();
  for (const ev of events) {
    if (ev.kind !== "lifecycle") continue;
    const phase = phaseForEvent(ev.event_type);
    if (phase === null) continue;
    const bucket = byPhase.get(phase) ?? [];
    bucket.push(ev);
    byPhase.set(phase, bucket);
  }
  const rows: PhaseRow[] = [];
  for (const phase of PHASE_ORDER) {
    const evs = byPhase.get(phase);
    if (evs && evs.length > 0) {
      rows.push({ phase, label: PHASE_LABELS[phase], events: evs });
    }
  }
  return rows;
}

/**
 * Concatenate streamed answer text in arrival order.
 *
 * A tool-using turn can contain several model requests. Token deltas inside one
 * request remain byte-for-byte adjacent, while the first text from a later
 * request begins a new paragraph. Delaying the separator until text arrives
 * avoids blank trailing paragraphs for tool-only requests.
 */
export function collectText(events: StreamEvent[]): string {
  // Streaming calls this on every frame, and several derived values call it
  // per turn. Re-joining thousands of deltas each time made a long answer
  // quadratic. The fold is append-only, so it resumes from where it stopped
  // as long as the prefix it saw is still the prefix (same first and last
  // event objects — true both for in-place pushes and for `[...events, e]`).
  const first = events[0];
  if (first === undefined) return "";
  const cached = textFolds.get(first);
  let state: TextFold =
    cached !== undefined && cached.count <= events.length && events[cached.count - 1] === cached.last
      ? cached
      : { count: 0, last: first, text: "", paragraphPending: false, requestStart: 0 };
  if (state.count === events.length) return state.text;
  let { text, paragraphPending, requestStart } = state;

  for (let i = state.count; i < events.length; i += 1) {
    const ev = events[i];
    if (ev.kind === "lifecycle" && ev.event_type === "model_request_started") {
      if (text.length > 0) paragraphPending = true;
      requestStart = text.length;
      continue;
    }
    // Quiet UI visual answers — a local model's answer whose raiker: block
    // could not be drawn is asked once more for the whole answer, corrected.
    // The first answer had already streamed, so the owner saw it twice: once
    // as written and again corrected. The runtime says it is retrying; the
    // uncorrected text is withdrawn here and the corrected one takes its place.
    if (ev.kind === "lifecycle" && ev.event_type === "typed_block_retry") {
      text = text.slice(0, requestStart).replace(/\n+$/, "");
      paragraphPending = false;
      continue;
    }
    if (ev.kind !== "text_delta" || ev.text.length === 0) continue;

    if (paragraphPending) {
      const trailingNewlines = text.match(/\n*$/)?.[0].length ?? 0;
      const leadingNewlines = ev.text.match(/^\n*/)?.[0].length ?? 0;
      text += "\n".repeat(Math.max(0, 2 - trailingNewlines - leadingNewlines));
      paragraphPending = false;
    }
    text += ev.text;
  }

  state = { count: events.length, last: events[events.length - 1], text, paragraphPending, requestStart };
  textFolds.set(first, state);
  return text;
}

interface TextFold {
  count: number;
  last: StreamEvent;
  text: string;
  paragraphPending: boolean;
  requestStart: number;
}
const textFolds = new WeakMap<StreamEvent, TextFold>();

/**
 * A rejoined turn whose replay buffer filled: how much activity this page did
 * not receive. The answer still arrives; only the events between are missing.
 * The last marker wins, because the host sends the final count before the answer.
 */
export function replayGap(events: StreamEvent[]): number | null {
  let dropped: number | null = null;
  for (const ev of events) {
    if (ev.kind === "lifecycle" && ev.event_type === "replay_gap") {
      const count = Number(ev.payload?.dropped_events);
      if (Number.isFinite(count) && count > 0) dropped = count;
    }
  }
  return dropped;
}

/** The sentence a page shows for a replay gap. */
export function replayGapNote(dropped: number): string {
  const what = dropped === 1 ? "1 step of activity" : `${dropped.toLocaleString()} steps of activity`;
  return `This page rejoined a long turn and missed ${what}. The answer is complete; reload the conversation to see the full record.`;
}

/** A short, plain-English summary of a single lifecycle event for the timeline. */
export function summarizeEvent(ev: StreamEvent): string {
  const p = ev.payload ?? {};
  switch (ev.event_type) {
    case "prompt_normalised":
      return "Prompt normalised.";
    case "intent_classified":
      return `Intent: ${str(p.intent)}${p.confidence !== undefined ? ` (confidence ${p.confidence})` : ""}.`;
    case "risk_classified":
      return `Risk: ${str(p.risk_level)}${p.requires_approval ? " — approval required" : ""}.`;
    case "context_gathered":
      return "Workspace context gathered (bounded local metadata only).";
    // FIXED-1429 — these two are the governance pipeline's pre-flight review,
    // not the plan an owner asks for in Build's Plan posture. "No plan required"
    // sat under a Plan turn that was busy writing one (RT-TOOL-22).
    case "plan_created":
      return "Governance review: multi-step checks planned before acting.";
    case "plan_skipped":
      return "Governance review: a single safe step, so no pre-flight checks were needed.";
    case "agent_plan_updated":
      return `Plan updated: ${str(p.completed)} of ${str(p.total)} step(s) done${p.current_step ? ` — now ${str(p.current_step)}` : ""}.`;
    case "agent_plan_replayed":
      return "The standing plan for this conversation was carried into the turn.";
    case "subagent_completed": {
      const tools = Array.isArray(p.tools_used) ? p.tools_used.join(", ") : "";
      return `Subagent ${str(p.name) || "run"} finished ${str(p.steps_executed)} read-only step(s)${tools ? ` (${tools})` : ""}.`;
    }
    case "turn_sources_recorded": {
      const kinds = Array.isArray(p.kinds) ? p.kinds.join(", ") : "";
      return `Recorded ${str(p.recorded)} source(s) this turn${kinds ? ` (${kinds})` : ""}; ${str(p.total)} in total.`;
    }
    case "model_tool_calls_dropped":
      return `${str(p.accepted)} of ${str(p.proposed)} tool call(s) accepted — ${str(p.reason)}.`;
    case "model_tool_calls_queued":
      return `${str(p.queued)} of ${str(p.proposed)} tool call(s) queued behind decision ${str(p.queue_position)} of ${str(p.queue_total)}.`;
    case "model_request_started":
      return `Model request started (${str(p.provider)} / ${str(p.model)}).`;
    case "model_request_completed":
      return `Model responded (finish: ${str(p.finish_reason)}${p.tool_call_count !== undefined ? `, ${p.tool_call_count} tool call(s)` : ""}).`;
    case "model_request_failed":
      return `Model request failed safely: ${str(p.safe_error_code) || str(p.finish_reason)}.`;
    case "model_request_retried":
      return `Retried ${str(p.provider)} / ${str(p.model)} once after ${str(p.reason) || "a connection failure"}.`;
    case "model_reply_stopped":
      return `Stopped a reply from ${str(p.provider)} / ${str(p.model)} that was repeating itself.`;
    case "model_request_stopped":
      return `Stopped the request to ${str(p.provider)} / ${str(p.model)} because you asked.`;
    case "model_fallback_engaged":
      return `Switched to ${str(p.provider)} / ${str(p.model)} (fallback ${str(p.fallback_rank)})${
        p.after_provider ? ` because ${str(p.after_provider)} was unavailable${p.after_reason ? ` — ${str(p.after_reason)}` : ""}` : ""
      }.`;
    case "model_tool_call_rejected":
      return `Tool call rejected: ${str(p.tool_name)} — ${str(p.reason)}.`;
    case "model_tool_call_refused": {
      const reasons = Array.isArray(p.reasons) ? p.reasons.join(", ") : str(p.reasons);
      // "Refused" rather than "denied": the call was refused, the turn was not.
      return `Policy refused ${str(p.tool_name)}${reasons ? ` — ${reasons}` : ""}. The other calls in this batch were decided separately.`;
    }
    case "replay_gap":
      return `Rejoined part-way: ${str(p.dropped_events)} event(s) were not replayed to this page.`;
    case "verification_started":
      return "Verification started.";
    case "verification_completed":
      return verificationSummary(p);
    default:
      return ev.event_type;
  }
}

function verificationSummary(p: Record<string, unknown>): string {
  const status = str(p.status) || str(p.result);
  return status ? `Verification completed: ${status}.` : "Verification completed.";
}

function str(v: unknown): string {
  return v === undefined || v === null ? "" : String(v);
}

/**
 * One line that says what a running turn is doing now, changing in place:
 * "Thinking", "Reading notes.md", "Writing", "Reconnecting…". The newest
 * meaningful event wins; text arriving after a tool means it is writing again.
 */
export function liveStatus(events: StreamEvent[]): { label: string; tone: "work" | "warn" } {
  for (let i = events.length - 1; i >= 0; i -= 1) {
    const ev = events[i];
    if (ev.kind === "lifecycle" && ev.event_type === "stream_reconnecting") {
      const attempt = Number(ev.payload?.attempt ?? 1);
      return { label: attempt > 1 ? `Connection dropped — reconnecting (try ${attempt})…` : "Connection dropped — reconnecting…", tone: "warn" };
    }
    if (ev.kind === "text_delta" && ev.text !== "") return { label: "Writing", tone: "work" };
    if (ev.kind === "tool") {
      const payload = ev.payload ?? {};
      const label = typeof payload.label === "string" && payload.label !== "" ? payload.label : typeof payload.tool_name === "string" ? payload.tool_name : "a tool";
      const action = typeof payload.action === "string" && payload.action !== "" ? ` ${payload.action}` : "";
      if (ev.event_type === "tool_started") return { label: `${label}${action}`.trim(), tone: "work" };
      return { label: "Thinking", tone: "work" };
    }
    if (ev.kind === "lifecycle") {
      const phase = phaseForEvent(ev.event_type);
      if (phase !== null) return { label: LIVE_PHASE[phase], tone: "work" };
    }
  }
  return { label: "Thinking", tone: "work" };
}

const LIVE_PHASE: Record<PhaseId, string> = {
  gather: "Gathering context",
  plan: "Planning",
  act: "Working",
  verify: "Checking the result",
};
