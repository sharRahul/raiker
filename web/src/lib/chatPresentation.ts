import type { StreamEvent } from "./apiTypes";
import type { IconName } from "./icons";

/**
 * The families the runtime sorts tools into (`raiker/tools/presentation.py`).
 * `tool` is the neutral fallback for anything it does not recognise.
 */
export type ToolFamily =
  | "file-read"
  | "file-write"
  | "shell"
  | "web"
  | "repository"
  | "connector"
  | "memory"
  | "subagent"
  | "plan"
  | "tool";

/** One glyph per family. An unknown family is still a tool. */
const FAMILY_ICON: Record<ToolFamily, IconName> = {
  "file-read": "file",
  "file-write": "file-edit",
  shell: "terminal",
  web: "globe",
  repository: "branch",
  connector: "connections",
  memory: "memory",
  subagent: "agent",
  plan: "tasks",
  tool: "tool",
};

export function familyIcon(family: string): IconName {
  return FAMILY_ICON[family as ToolFamily] ?? "tool";
}

/**
 * What happened to one call, in the order the transcript cares about: still
 * running, waiting on the owner, finished, or stopped before it ran.
 */
export type ToolCallState =
  | "running"
  | "waiting"
  | "success"
  | "failed"
  | "denied"
  | "refused";

export interface ToolCallRow {
  /** The action id, which is what pairs a `tool_started` with its outcome. */
  actionId: string;
  toolName: string;
  family: ToolFamily;
  /** The tool in the owner's language, resolved server-side. */
  label: string;
  /** What it acted on. Resolved and redacted server-side; never assembled here. */
  action: string;
  state: ToolCallState;
  /** Named reasons, present only for a refusal or a failure. */
  reasons: string[];
  remediationRoute?: string;
  /** The switch that refused this call, when that was the only reason. */
  gateCapability?: string;
  /** A suggested connection: the card under the row, from the catalogue. */
  connection?: ConnectionSuggestion;
  /** A web read's alerts (owner's decision 2026-10-25: alert, never refuse). */
  alerts?: { kind: string; message: string }[];
}

/**
 * A web read's refusal in words. These are the SSRF guard's answers: a row that
 * read `refused — web_host_unverified:duckduckgo.com` told the owner nothing
 * they could act on. Any other code is shown as it was.
 */
const WEB_REFUSALS: Record<string, string> = {
  web_host_unverified: "could not check where it leads through your proxy",
  web_host_not_public: "it points inside your own network",
  web_host_unresolved: "that name does not resolve",
  web_url_invalid: "not a web address",
  web_url_not_https: "not a secure (https) address",
  web_fetch_failed: "the page did not load",
  web_too_many_redirects: "the page kept redirecting",
  web_search_failed: "the search did not work",
  web_search_bad_response: "the search gave an answer Raiker could not read",
  web_search_no_results_in_domains: "nothing found on the sites it asked for",
  web_egress_blocked: "web access is blocked here",
};

/**
 * Governance refusals in words. Internal bookkeeping codes (that the runtime's
 * own protection was kept) carry no news for the owner and are dropped.
 */
const POLICY_REFUSALS: Record<string, string> = {
  disabled_by_capability_gate: "turned off in Permissions",
  denied_by_decision_mode: "set to Never in Permissions",
  path_outside_workspace: "outside the workspace",
  protected_path: "a protected folder",
  not_found: "it does not exist",
};
const SILENT_REASONS = new Set(["runtime_protection_preserved"]);

function httpWords(status: string): string {
  if (status === "401" || status === "403") return `the site does not allow it (${status})`;
  if (status === "404" || status === "410") return `the page is not there (${status})`;
  if (status === "429") return "the site asked to slow down (429)";
  return `the site answered with an error (${status})`;
}

export function reasonWords(code: string): string {
  const family = code.split(":")[0];
  const exit = /^exit_code:(-?\d+)$/.exec(code);
  if (exit !== null) return `the command finished with exit code ${exit[1]}`;
  const http = /^web_http_error:(\d+)$/.exec(code);
  if (http !== null) return httpWords(http[1]);
  return WEB_REFUSALS[family] ?? POLICY_REFUSALS[family] ?? code;
}

/** The reasons worth showing, in words, without internal bookkeeping codes. */
export function shownReasons(codes: readonly string[]): string[] {
  const kept = codes.filter((code) => !SILENT_REASONS.has(code.split(":")[0]));
  return [...new Set((kept.length > 0 ? kept : codes).map(reasonWords))];
}

function alertsFrom(raw: unknown): { kind: string; message: string }[] {
  if (!Array.isArray(raw)) return [];
  return raw
    .filter((entry): entry is Record<string, unknown> => typeof entry === "object" && entry !== null)
    .map((entry) => ({ kind: str(entry.kind), message: str(entry.message) }))
    .filter((entry) => entry.message !== "")
    .slice(0, 6);
}

export interface ConnectionSuggestion {
  connectorId: string;
  service: string;
  connected: boolean;
  /** Model-written; rendered as text. */
  reason: string;
  href: string;
}

function connectionFrom(raw: unknown): ConnectionSuggestion | null {
  if (typeof raw !== "object" || raw === null) return null;
  const entry = raw as Record<string, unknown>;
  const connectorId = str(entry.connector_id);
  const href = str(entry.href);
  // Only an address inside Raiker's own Connections page is drawn as a link.
  if (connectorId === "" || !href.startsWith("#/connections?add=")) return null;
  return {
    connectorId,
    service: str(entry.service) || connectorId,
    connected: entry.connected === true,
    reason: str(entry.reason),
    href,
  };
}

const STATES: Record<string, ToolCallState> = {
  running: "running",
  waiting: "waiting",
  success: "success",
  failed: "failed",
  denied: "denied",
  refused: "refused",
};

function str(value: unknown): string {
  return typeof value === "string" ? value : "";
}

/**
 * Every tool call this turn made, in call order.
 *
 * Built only from `kind: "tool"` events, which the runtime emits beside the
 * durable `tool_started` / `tool_completed` / `tool_failed` record. The client
 * never derives a row from raw arguments: the family, the label and the action
 * phrase are decided in `raiker/tools/presentation.py`, where the same redaction
 * the event log applies is applied first. A row here can therefore never say
 * more than the audit trail does.
 *
 * A call is keyed by its action id, so the settled event replaces the pending
 * one in place rather than adding a second line. A call that failed before it
 * ever started — an unperformable proposal, a contained capability — arrives as
 * one event and opens its row already settled.
 */
const activityMemo = new WeakMap<StreamEvent[], { count: number; last: StreamEvent | undefined; rows: ToolCallRow[] }>();

/**
 * The tool calls in a turn's events. Memoised by the events list: the context
 * panel reads this for every turn on every streamed frame, and a finished
 * turn's list never changes.
 */
export function toolActivity(events: StreamEvent[]): ToolCallRow[] {
  const memo = activityMemo.get(events);
  const last = events[events.length - 1];
  if (memo !== undefined && memo.count === events.length && memo.last === last) return memo.rows;
  const rows = computeToolActivity(events);
  activityMemo.set(events, { count: events.length, last, rows });
  return rows;
}

function computeToolActivity(events: StreamEvent[]): ToolCallRow[] {
  const rows: ToolCallRow[] = [];
  const byAction = new Map<string, number>();
  for (const event of events) {
    if (event.kind !== "tool") continue;
    const payload = event.payload ?? {};
    const toolName = str(payload.tool_name);
    if (toolName === "") continue;
    const actionId = str(payload.action_id) || `${toolName}:${rows.length}`;
    const reasons = Array.isArray(payload.reasons)
      ? payload.reasons.filter((reason): reason is string => typeof reason === "string")
      : [];
    const reason = str(payload.reason);
    const remediationRoute = str(payload.remediation_route);
    const gateCapability = str(payload.capability);
    const connection = connectionFrom(payload.connection);
    const alerts = alertsFrom(payload.alerts);
    const row: ToolCallRow = {
      actionId,
      toolName,
      family: (str(payload.family) || "tool") as ToolFamily,
      label: str(payload.label) || toolName,
      action: str(payload.action),
      state: STATES[str(payload.status)] ?? "running",
      reasons: shownReasons(reasons.length > 0 ? reasons : reason ? [reason] : []),
      ...(remediationRoute ? { remediationRoute } : {}),
      ...(gateCapability ? { gateCapability } : {}),
      ...(connection ? { connection } : {}),
      ...(alerts.length > 0 ? { alerts } : {}),
    };
    const existing = byAction.get(actionId);
    if (existing === undefined) {
      byAction.set(actionId, rows.length);
      rows.push(row);
      continue;
    }
    // Merge, never replace. A later event can legitimately carry less than the
    // one that opened the row — the event that settles a call after an approval
    // names the action and its outcome and nothing else, because the row it is
    // settling already knows the rest. Replacing would blank the label and the
    // action phrase at the exact moment the owner looks to see what happened.
    const before = rows[existing];
    rows[existing] = {
      ...before,
      ...row,
      family: row.family !== "tool" ? row.family : before.family,
      label: str(payload.label) || before.label,
      action: row.action || before.action,
      reasons: row.reasons.length > 0 ? row.reasons : before.reasons,
      ...(row.remediationRoute || before.remediationRoute
        ? { remediationRoute: row.remediationRoute ?? before.remediationRoute }
        : {}),
      ...(row.gateCapability || before.gateCapability ? { gateCapability: row.gateCapability ?? before.gateCapability } : {}),
      ...(row.connection || before.connection ? { connection: row.connection ?? before.connection } : {}),
      ...(row.alerts || before.alerts ? { alerts: row.alerts ?? before.alerts } : {}),
    };
  }
  return rows;
}

/** True while at least one call on this turn has not settled. */
export function hasRunningTool(rows: ToolCallRow[]): boolean {
  return rows.some((row) => row.state === "running");
}

/**
 * The model's own reasoning for this turn, in arrival order.
 *
 * Empty means the turn produced none — reasoning was off, the model did not
 * think, or the provider does not return it. Nothing stands in for absent
 * reasoning.
 */
export function collectReasoning(events: StreamEvent[]): string {
  let text = "";
  // Thinking again after a step is a new thought: without the break the two ran
  // together as "…this comparison.The search…".
  let stepped = false;
  for (const event of events) {
    if (event.kind === "tool") stepped = true;
    // A refused step sends no tool event, but the model is asked again.
    if (event.kind === "lifecycle" && event.event_type === "model_request_started") stepped = true;
    if (event.kind !== "reasoning_delta" || event.text.length === 0) continue;
    if (stepped && text !== "") text = `${text.trimEnd()}\n\n`;
    stepped = false;
    text += event.text;
  }
  return text;
}

/**
 * The one line above the running turn's controls that says what it
 * is doing now.
 *
 * Read from the turn's own events, never invented: a call waiting on the owner
 * wins, then the call in flight (its label and what it acts on, both resolved
 * server-side). Otherwise it says nothing: before the first token the
 * transcript already shows its own "Working…", and an answer being written is
 * on screen as it arrives. No percentages and no "thinking".
 */
export function workingLine(rows: readonly ToolCallRow[]): string {
  const waiting = rows.find((row) => row.state === "waiting");
  // A question is not a decision: the turn waits for an answer.
  if (waiting) return waiting.toolName === "ask_owner_question" ? "Waiting for your answer" : "Waiting for your decision";
  const inFlight = [...rows].reverse().find((row) => row.state === "running");
  if (inFlight) return inFlight.action ? `${inFlight.label} · ${inFlight.action}` : inFlight.label;
  return "";
}

export interface TurnOutcome {
  readonly label: "Completed" | "Partially completed" | "Not done" | "Outcome unknown";
  readonly detail: string;
  readonly tone: "done" | "partial" | "not-done" | "unknown";
}

/**
 * The reply a stopped turn stores when it had written nothing yet: the
 * gateway's and the runtime's own notice (`STOPPED_NOTICE` in
 * `conversation_history.py`). The page already says the turn was stopped in
 * its own line, so a bubble holding only this would say it twice.
 */
const STOP_NOTICES = new Set([
  "Stopped by user at a safe boundary.",
  "Stopped at your request, at a safe boundary.",
]);

/** What a paused turn's stored reply says (`PAUSED_NOTICE`); the page's own line says it too. */
const PAUSE_NOTICE = "Paused at your request, at a safe boundary. Resume to carry on from here.";

/**
 * The answer a stopped turn shows: what it had written, with the stored stop
 * notice taken off. Anything the model streamed before the stop is kept, and
 * the steps that finished (which the runtime appends after the notice) stay.
 */
export function stoppedAnswer(status: string | null | undefined, answer: string): string {
  if (status !== "stopped") return answer;
  const trimmed = answer.trim();
  // The pause notice is a paragraph of its own after whatever was written.
  const paragraphs = trimmed.split("\n\n");
  if (paragraphs.includes(PAUSE_NOTICE)) {
    return paragraphs.filter((paragraph) => paragraph !== PAUSE_NOTICE).join("\n\n");
  }
  if (STOP_NOTICES.has(trimmed)) return "";
  for (const notice of STOP_NOTICES) {
    if (trimmed.startsWith(`${notice}\n`)) return trimmed.slice(notice.length).trim();
  }
  return answer;
}

/**
 * One line under a settled turn that did something, saying how it
 * ended.
 *
 * Only for turns that used tools: a plain answer needs no "Completed" under it.
 * Stopped and parked turns already say so in their own words. A call that
 * never reported an outcome makes the whole turn's outcome unknown, because
 * Raiker cannot say whether it happened; a refused or failed call among
 * successful ones makes it partial.
 */
export function turnOutcome(status: string | null | undefined, rows: readonly ToolCallRow[]): TurnOutcome | null {
  if (!status || status === "stopped" || status === "needs_approval") return null;
  if (status === "failed") return { label: "Not done", detail: "The turn failed before it finished.", tone: "not-done" };
  if (status === "denied") return { label: "Not done", detail: "An action it needed was not allowed.", tone: "not-done" };
  if (rows.length === 0) return null;
  const unsettled = rows.filter((row) => row.state === "running" || row.state === "waiting").length;
  const stopped = rows.filter((row) => row.state === "failed" || row.state === "denied" || row.state === "refused").length;
  const steps = `${rows.length} step${rows.length === 1 ? "" : "s"}`;
  if (unsettled > 0) {
    return { label: "Outcome unknown", detail: `${unsettled} of ${steps} did not report how it ended.`, tone: "unknown" };
  }
  if (stopped > 0) {
    return { label: "Partially completed", detail: `${stopped} of ${steps} did not go through.`, tone: "partial" };
  }
  return { label: "Completed", detail: steps, tone: "done" };
}

/**
 * A turn Raiker refused before sending it, and where the owner changes that.
 *
 * An execution profile that does not allow the model, or a project
 * whose RAIKER.md needs review, ends the stream with its own final event. Such
 * a turn was never sent, so it is drawn the way a goal step's refusal is: the
 * reason in words and one link to the setting, never *Not done — The turn
 * failed before it finished*.
 */
export interface TurnRefusal {
  label: string;
  message: string;
  href: string;
  action: string;
}

const REFUSAL_ACTIONS: Record<string, { action: string; fallback: string }> = {
  execution_profile_refused: { action: "Open Settings", fallback: "#/settings?tab=execution-profiles" },
  instruction_files_need_review: { action: "Review RAIKER.md", fallback: "#/projects" },
};

export function refusalFromFinal(event: {
  event_type?: string | null;
  payload?: unknown;
  response?: { message?: string | null } | null;
}): TurnRefusal | null {
  const known = event.event_type ? REFUSAL_ACTIONS[event.event_type] : undefined;
  if (!known) return null;
  const payload = (event.payload ?? {}) as Record<string, unknown>;
  const route = typeof payload.settings_route === "string" && payload.settings_route.startsWith("#/") ? payload.settings_route : known.fallback;
  const message =
    (typeof payload.message === "string" && payload.message) || event.response?.message || "Raiker did not send this turn.";
  // The label already says it; "Not sent · Not sent: …" read twice.
  return { label: "Not sent", message: message.replace(/^Not sent:\s*/i, ""), href: route, action: known.action };
}

/** One family, counted, in a few words: "read 2 files", "ran 1 command". */
const FAMILY_WORDS: Record<ToolFamily | "question", [string, string]> = {
  "file-read": ["read", "file"],
  "file-write": ["edited", "file"],
  shell: ["ran", "command"],
  web: ["searched", "page"],
  repository: ["used", "repository step"],
  connector: ["used", "connector"],
  memory: ["used", "memory"],
  subagent: ["ran", "helper"],
  plan: ["updated", "plan"],
  question: ["asked", "question"],
  tool: ["used", "tool"],
};

/**
 * The folded steps line: "3 steps · read 2 files, ran 1 command". Families
 * keep the order they first appear in, and at most three are named.
 */
export function stepsSummary(families: readonly string[]): string {
  const counts = new Map<keyof typeof FAMILY_WORDS, number>();
  for (const family of families) {
    const known = (family in FAMILY_WORDS ? family : "tool") as keyof typeof FAMILY_WORDS;
    counts.set(known, (counts.get(known) ?? 0) + 1);
  }
  const parts = [...counts].slice(0, 3).map(([family, n]) => {
    const [verb, noun] = FAMILY_WORDS[family];
    return noun === "memory" ? `${verb} memory` : `${verb} ${n} ${noun}${n === 1 ? "" : "s"}`;
  });
  const total = families.length;
  return `${total} ${total === 1 ? "step" : "steps"} · ${parts.join(", ")}`;
}
