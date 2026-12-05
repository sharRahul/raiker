import { afterEach, expect, it, vi } from "vitest";
import { api } from "../../api";
import { TurnContinuity } from "./turnContinuity.svelte";

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason: Error) => void;
  const promise = new Promise<T>((yes, no) => { resolve = yes; reject = no; });
  return { promise, resolve, reject };
}
const origin = (session: string): Awaited<ReturnType<typeof api.conversationBranchOrigin>> => ({ session_id: session, source_session_id: "root_" + session, source_title: session, forked_from_checkpoint_id: "checkpoint_" + session, summary: session, created_at: "2026-12-03T10:00:00Z" });
const checkpoint = (id: string, turn = "turn"): Awaited<ReturnType<typeof api.checkpoints>>[number] => ({ checkpoint_id: id, session_id: "session", turn_id: turn, task_id: null, checkpoint_type: "tool", created_at: "2026-12-03T10:00:00Z", summary: null, last_event_id: null, can_restore_state: true, can_restore_files: true });
const branch = (): Awaited<ReturnType<typeof api.branchConversation>> => ({ status: "forked", checkpoint_id: "cp", source_session_id: "session", session_id: "branch", title: "Branch", summary: "", memory_candidate_count: 0, seed_manifest_path: "" });
afterEach(() => { vi.restoreAllMocks(); window.location.hash = ""; });

it.each(["success", "failure"])("ignores late branch-origin %s from a previous conversation", async (outcome) => {
  let session = "old";
  const pending = deferred<Awaited<ReturnType<typeof api.conversationBranchOrigin>>>();
  vi.spyOn(api, "conversationBranchOrigin").mockReturnValueOnce(pending.promise).mockResolvedValueOnce(origin("current"));
  const continuity = new TurnContinuity(() => session, () => false, () => {}, () => {});
  const old = continuity.loadBranchOrigin("old");
  session = "current";
  await continuity.loadBranchOrigin("current");
  if (outcome === "success") pending.resolve(origin("old")); else pending.reject(new Error("Old origin failed"));
  await old;
  expect(continuity.branchOrigin?.source_title).toBe("current");
});

it("does not restore a branch banner after starting a fresh conversation", async () => {
  let session: string | null = "old";
  const pending = deferred<Awaited<ReturnType<typeof api.conversationBranchOrigin>>>();
  vi.spyOn(api, "conversationBranchOrigin").mockReturnValueOnce(pending.promise);
  const continuity = new TurnContinuity(() => session, () => false, () => {}, () => {});
  const old = continuity.loadBranchOrigin("old");
  session = null;
  await continuity.loadBranchOrigin(null);
  pending.resolve(origin("old"));
  await old;
  expect(continuity.branchOrigin).toBeNull();
});

it.each(["success", "failure"])("keeps a delayed rewind %s off a newly selected conversation", async (outcome) => {
  let session = "old";
  const pending = deferred<Awaited<ReturnType<typeof api.checkpoints>>>();
  vi.spyOn(api, "checkpoints").mockReturnValueOnce(pending.promise);
  let notice: string | null;
  let closed = false;
  const continuity = new TurnContinuity(() => session, () => false, (value) => { notice = value; }, () => { closed = true; });
  const old = continuity.rewindFromTurn("turn");
  session = "current";
  notice = "Current conversation";
  if (outcome === "success") pending.resolve([checkpoint("old")]); else pending.reject(new Error("Old checkpoints failed"));
  await old;
  expect(continuity.rewindCheckpointId).toBeNull();
  expect(notice).toBe("Current conversation");
  expect(closed).toBe(false);
});

it("keeps the latest rewind selection in the same conversation", async () => {
  const pending = deferred<Awaited<ReturnType<typeof api.checkpoints>>>();
  vi.spyOn(api, "checkpoints").mockReturnValueOnce(pending.promise).mockResolvedValueOnce([checkpoint("current", "current_turn")]);
  const continuity = new TurnContinuity(() => "session", () => false, () => {}, () => {});
  const old = continuity.rewindFromTurn("turn");
  await continuity.rewindFromTurn("current_turn");
  pending.resolve([checkpoint("old")]);
  await old;
  expect(continuity.rewindCheckpointId).toBe("current");
});

it("does not create a branch after leaving its conversation during the checkpoint read", async () => {
  let session = "old";
  const pending = deferred<Awaited<ReturnType<typeof api.checkpoints>>>();
  vi.spyOn(api, "checkpoints").mockReturnValueOnce(pending.promise);
  const create = vi.spyOn(api, "branchConversation").mockResolvedValue(branch());
  const continuity = new TurnContinuity(() => session, () => false, () => {}, () => {});
  const old = continuity.branchFromTurn("turn");
  session = "current";
  window.location.hash = "#/new-chat?session=current";
  pending.resolve([checkpoint("cp")]);
  await old;
  expect(window.location.hash).toBe("#/new-chat?session=current");
  expect(create).not.toHaveBeenCalled();
});

it("does not redirect away from another page when a branch finishes", async () => {
  const pending = deferred<Awaited<ReturnType<typeof api.branchConversation>>>();
  const started = deferred<void>();
  vi.spyOn(api, "checkpoints").mockResolvedValue([checkpoint("cp")]);
  vi.spyOn(api, "branchConversation").mockImplementation(() => { started.resolve(); return pending.promise; });
  window.location.hash = "#/new-chat?session=session";
  const continuity = new TurnContinuity(() => "session", () => false, () => {}, () => {});
  const work = continuity.branchFromTurn("turn");
  await started.promise;
  window.location.hash = "#/memory";
  pending.resolve(branch());
  await work;
  expect(window.location.hash).toBe("#/memory");
});

it.each(["success", "failure"])("keeps a compaction %s notice with its initiating conversation", async (outcome) => {
  let session = "old";
  const pending = deferred<Awaited<ReturnType<typeof api.compactConversation>>>();
  vi.spyOn(api, "compactConversation").mockReturnValueOnce(pending.promise);
  let notice: string | null;
  const continuity = new TurnContinuity(() => session, () => false, (value) => { notice = value; }, () => {});
  const work = continuity.compactThroughTurn("turn");
  session = "current";
  notice = "Current conversation";
  if (outcome === "success") pending.resolve({ session_id: "old", compacted: true, source_turn_count: 2 }); else pending.reject(new Error("Old compaction failed"));
  await work;
  expect(notice).toBe("Current conversation");
});

it("still opens a branch requested from the current conversation", async () => {
  vi.spyOn(api, "checkpoints").mockResolvedValue([checkpoint("cp")]);
  vi.spyOn(api, "branchConversation").mockResolvedValue(branch());
  window.location.hash = "#/new-chat?session=session";
  const continuity = new TurnContinuity(() => "session", () => false, () => {}, () => {});
  await continuity.branchFromTurn("turn");
  expect(window.location.hash).toBe("#/new-chat?session=branch");
});

it("cannot reopen rewind after the owner closes it while its checkpoint is loading", async () => {
  const pending = deferred<Awaited<ReturnType<typeof api.checkpoints>>>();
  vi.spyOn(api, "checkpoints").mockReturnValueOnce(pending.promise);
  const continuity = new TurnContinuity(() => "session", () => false, () => {}, () => {});
  const work = continuity.rewindFromTurn("turn");
  continuity.closeRewind();
  pending.resolve([checkpoint("old")]);
  await work;
  expect(continuity.rewindCheckpointId).toBeNull();
  expect(continuity.rewindingTurn).toBeNull();
});

it("invalidates a pending rewind on reset even if the same session is revisited", async () => {
  const pending = deferred<Awaited<ReturnType<typeof api.checkpoints>>>();
  vi.spyOn(api, "checkpoints").mockReturnValueOnce(pending.promise);
  const continuity = new TurnContinuity(() => "session", () => false, () => {}, () => {});
  const work = continuity.rewindFromTurn("turn");
  continuity.reset();
  pending.resolve([checkpoint("old")]);
  await work;
  expect(continuity.rewindCheckpointId).toBeNull();
});
