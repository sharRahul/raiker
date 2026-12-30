import { describe, expect, it } from "vitest";
import { liveAgents, type LiveAgentSources } from "./liveAgents";
import type { ApprovalView, BrainView, WorkThread } from "./apiTypes";
import { taskView } from "./test-helpers";

const thread = (over: Partial<WorkThread> = {}): WorkThread => ({
  session_id: "s1", title: "Trip plan", kind: "chat", updated_at: "2026-12-29T10:00:00Z", turn_count: 1, origin: "chat",
  project_id: null, project_name: null, task_id: null, task_status: null, cadence: null, next_run_at: null, waiting_on: null,
  pinned: false, archived: false, tags: [], incognito: false, live_turn: null, ...over,
});
const LIVE = { turn_id: "t1", started_at: "2026-12-29T10:00:00Z", persona: "", model: "" };
const approval = (over: Partial<ApprovalView> = {}) => ({
  approval_id: "a1", tool_name: "write_file", session_id: "s1", turn_id: "t1", created_at: "2026-12-29T10:01:00Z",
  is_expired: false, target: "notes.md", ...over,
}) as ApprovalView;
const rows = (over: Partial<LiveAgentSources> = {}) => liveAgents({
  tasks: [], threads: [], approvals: [], foreground: {}, brain: null, personas: new Map(), taskStep: (task) => task.current_step ?? "", ...over,
});

describe("what is live on Home", () => {
  it("is empty when no conversation runs and nothing waits", () => {
    expect(rows({ threads: [thread()] })).toEqual([]);
  });

  it("names who answers a turn, by persona and otherwise by model, and what Stop reaches", () => {
    const [persona] = rows({ threads: [thread({ origin: "build", live_turn: { ...LIVE, persona: "Editor", model: "m-1" } })] });
    expect(persona).toMatchObject({ kind: "Build", who: "Editor", href: "#/build?session=s1", waiting: false,
      since: Date.parse(LIVE.started_at), turn: { sessionId: "s1", turnId: "t1" } });
    const [model] = rows({ threads: [thread({ live_turn: { ...LIVE, model: "m-1" } })] });
    expect(model.who).not.toBe("");
  });

  it("says the step this window knows, once per conversation", () => {
    const foreground = { chat: { id: "turn:chat", label: "Trip plan", step: "Reading notes.md", href: "#/new-chat?session=s1", waiting: false } };
    const live = rows({ threads: [thread({ live_turn: LIVE })], foreground });
    expect(live).toHaveLength(1);
    expect(live[0].step).toBe("Reading notes.md");
    // A conversation too new to be listed is still work in flight.
    expect(rows({ foreground })).toMatchObject([{ id: "turn:chat", title: "Trip plan" }]);
  });

  it("sends an approval to where its detail is, and a question to its conversation", () => {
    expect(rows({ threads: [thread()], approvals: [approval()] })[0]).toMatchObject({
      waiting: true, step: "Write file · notes.md", decision: { href: "#/approvals?item=a1", label: "Review" } });
    expect(rows({ threads: [thread({ origin: "build" })], approvals: [approval({ tool_name: "ask_owner_question", target: "" })] })[0]).toMatchObject({
      badge: { label: "waiting for your answer" }, decision: { href: "#/build?session=s1", label: "Answer" } });
    expect(rows({ threads: [thread()], approvals: [approval({ is_expired: true })] })).toEqual([]);
  });

  it("lists a routine parked on an approval once, first, with that approval", () => {
    const task = taskView({ task_id: "t9", title: "Digest", status: "waiting_for_approval", thread_session_id: "s9", recurrence: "daily", persona_id: "p1" });
    const live = rows({ tasks: [taskView({ task_id: "t8", status: "running" }), task],
      threads: [thread({ session_id: "s9", kind: "routine" })], approvals: [approval({ session_id: "s9" })], personas: new Map([["p1", "Editor"]]) });
    expect(live.map((row) => row.id)).toEqual(["task:t9", "task:t8"]);
    expect(live[0]).toMatchObject({ kind: "Routine", who: "Editor", decision: { href: "#/approvals?item=a1" } });
    // No record says when the other one began, so no time is claimed.
    expect(live[1].since).toBeNull();
  });

  it("lists a subagent only while the task that started it runs", () => {
    const brain = { nodes: [
      { node_id: "agent:x", node_type: "agent", label: "Researcher", status: "running" },
      { node_id: "agent:y", node_type: "agent", label: "Stale", status: "running" },
    ], edges: [{ source: "task:t8", target: "agent:x" }, { source: "task:gone", target: "agent:y" }] } as unknown as BrainView;
    const live = rows({ tasks: [taskView({ task_id: "t8", title: "Survey", status: "running" })], brain });
    expect(live.map((row) => row.title)).toEqual(["Survey", "Researcher"]);
    expect(live[1]).toMatchObject({ kind: "Subagent", href: "#/tasks?task=t8" });
    expect(live[1].task ?? live[1].turn).toBeUndefined();
  });
});
