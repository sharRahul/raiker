/**
 * What is running or waiting right now, as one list for Home.
 *
 * Every row is a record something else already owns: a task, the turn the host
 * is running in a conversation, a decision a conversation is parked on, or a
 * subagent of a running task. One piece of work is one row, so a routine whose
 * cycle waits on an approval is not listed again as that approval.
 */
import type { ApprovalView, BrainView, TaskView, WorkThread } from "./apiTypes";
import type { BadgeVariant } from "./types";
import type { LiveWorkItem } from "./liveWork.svelte";
import { waitingWords } from "./pendingApprovals.svelte";
import { conversationHref } from "./recentChats";
import { routeStateFromHash } from "./routeState";
import { modelName } from "./modelPresentation";
import { humanize } from "./format";
import { taskBadge, taskStatusLabel } from "./statusMaps";
import { taskDetailHref } from "./taskHistory";

export interface LiveAgent {
  id: string;
  title: string;
  href: string;
  /** What kind of work it is: "Chat", "Build", "Task", "Routine", "Subagent". */
  kind: string;
  /** Its persona, else its model; empty when the record names neither. */
  who: string;
  /** What it is doing, or what it waits for. */
  step: string;
  badge: { variant: BadgeVariant; label: string };
  /** True when it cannot move until the owner acts. */
  waiting: boolean;
  /** When this state began, in ms; null when no record says. */
  since: number | null;
  task?: TaskView;
  /** Set while a turn runs in this conversation, which is what Stop reaches. */
  turn?: { sessionId: string; turnId: string };
  /** Where the decision is made, with everything the owner sees before making it. */
  decision?: { href: string; label: string };
}

export interface LiveAgentSources {
  /** Tasks that are in flight or parked, not ones armed for a later slot. */
  tasks: readonly TaskView[];
  threads: readonly WorkThread[];
  approvals: readonly ApprovalView[];
  foreground: Readonly<Record<string, LiveWorkItem>>;
  brain: BrainView | null;
  personas: ReadonlyMap<string, string>;
  /** What a task is doing, in the board's own words. */
  taskStep: (task: TaskView) => string;
}

function instant(value: string | null | undefined): number | null {
  const at = Date.parse(value ?? "");
  return Number.isNaN(at) ? null : at;
}

function decisionFor(approval: ApprovalView, origin: string | undefined): { href: string; label: string } {
  // A question is answered where it was asked; anything else has its whole
  // detail in Approvals, and a compact row is not where it is approved.
  return approval.tool_name === "ask_owner_question"
    ? { href: conversationHref(approval.session_id, origin), label: "Answer" }
    : { href: `#/approvals?item=${encodeURIComponent(approval.approval_id)}`, label: "Review" };
}

function askedFor(approvals: readonly ApprovalView[]): string {
  const [first, ...rest] = approvals;
  const what = first.tool_name === "ask_owner_question" ? "Asked you a question" : humanize(first.tool_name);
  const target = first.target ? ` · ${first.target}` : "";
  return `${what}${target}${rest.length > 0 ? ` · ${rest.length} more after it` : ""}`;
}

const SURFACES: Record<string, string> = { build: "Build", design: "Design" };

export function liveAgents(sources: LiveAgentSources): LiveAgent[] {
  const waitingBySession = new Map<string, ApprovalView[]>();
  for (const approval of sources.approvals) {
    if (approval.is_expired) continue;
    waitingBySession.set(approval.session_id, [...(waitingBySession.get(approval.session_id) ?? []), approval]);
  }
  const threads = new Map(sources.threads.map((thread) => [thread.session_id, thread]));
  const rows: LiveAgent[] = [];

  for (const task of sources.tasks) {
    const session = task.thread_session_id;
    const asked = task.status === "waiting_for_approval" && session ? waitingBySession.get(session) : undefined;
    const persona = task.persona_id ? sources.personas.get(task.persona_id) : undefined;
    rows.push({
      id: `task:${task.task_id}`,
      title: task.title,
      href: taskDetailHref(task.task_id),
      kind: task.recurrence && task.recurrence !== "background" ? "Routine" : "Task",
      who: persona ?? (task.model ? modelName(task.model) : ""),
      step: asked ? askedFor(asked) : sources.taskStep(task),
      badge: { variant: taskBadge(task.status), label: taskStatusLabel(task.status) },
      waiting: task.status === "waiting_for_approval" || task.status === "paused",
      since: asked ? instant(asked[0].created_at) : session ? instant(threads.get(session)?.live_turn?.started_at) : null,
      task,
      ...(task.status === "waiting_for_approval"
        ? { decision: asked ? decisionFor(asked[0], task.surface) : { href: "#/approvals", label: "Review" } }
        : {}),
    });
  }

  // The window that runs a turn knows its current step; the host knows the rest.
  const steps = new Map<string, LiveWorkItem>();
  for (const item of Object.values(sources.foreground)) {
    const session = routeStateFromHash(item.href).sessionId;
    if (session !== null && threads.has(session)) steps.set(session, item);
    else rows.push({
      id: item.id, title: item.label, href: item.href, kind: item.id === "turn:build" ? "Build" : "Chat", who: "", step: item.step,
      badge: item.waiting ? { variant: "needs-approval", label: "waiting for you" } : { variant: "active", label: "running" },
      waiting: item.waiting, since: null,
    });
  }

  for (const thread of sources.threads) {
    if (thread.kind !== "chat") continue;
    const asked = waitingBySession.get(thread.session_id);
    const live = thread.live_turn ?? null;
    const here = steps.get(thread.session_id);
    if (!asked && !live && !here) continue;
    const base = {
      id: `chat:${thread.session_id}`,
      title: thread.title.trim() || "Untitled chat",
      href: conversationHref(thread.session_id, thread.origin),
      kind: SURFACES[thread.origin ?? ""] ?? "Chat",
      who: live ? live.persona || (live.model ? modelName(live.model) : "") : "",
      ...(live ? { turn: { sessionId: thread.session_id, turnId: live.turn_id } } : {}),
    };
    if (asked) {
      rows.push({ ...base, step: askedFor(asked), waiting: true, since: instant(asked[0].created_at),
        badge: { variant: "needs-approval", label: waitingWords(asked[0]).toLowerCase() },
        decision: decisionFor(asked[0], thread.origin) });
    } else {
      const waiting = here?.waiting ?? false;
      rows.push({ ...base, step: here?.step || "Working on the answer", waiting, since: instant(live?.started_at),
        badge: waiting ? { variant: "needs-approval", label: "waiting for you" } : { variant: "active", label: "running" } });
    }
  }

  // A subagent is stopped with the task that started it, so its row says which
  // task that is and carries no Stop of its own.
  const running = new Map(sources.tasks.map((task) => [`task:${task.task_id}`, task]));
  for (const node of sources.brain?.nodes ?? []) {
    if (node.node_type !== "agent" || node.status !== "running") continue;
    const parent = running.get(sources.brain?.edges.find((edge) => edge.target === node.node_id)?.source ?? "");
    if (!parent) continue;
    rows.push({
      id: node.node_id, title: node.label, href: taskDetailHref(parent.task_id), kind: "Subagent", who: "",
      step: `Working for ${parent.title}. It stops when that task does.`,
      badge: { variant: "active", label: "running" }, waiting: false, since: null,
    });
  }

  // What waits on the owner comes first: it is the work only they can move.
  return [...rows.filter((row) => row.waiting), ...rows.filter((row) => !row.waiting)];
}
