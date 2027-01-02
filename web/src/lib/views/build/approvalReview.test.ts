import { waitFor } from "@testing-library/svelte";
import { afterEach, expect, it, vi } from "vitest";
import { api } from "../../api";
import type { ApprovalView } from "../../apiTypes";
import { ApprovalReview } from "./approvalReview.svelte";

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason: Error) => void;
  const promise = new Promise<T>((yes, no) => { resolve = yes; reject = no; });
  return { promise, resolve, reject };
}
const approval = (session: string): ApprovalView => ({ approval_id: "approval_" + session, action_id: "action_" + session, status: "pending", tool_name: "write_file", capability: "file_write", risk_level: "medium", session_id: session, turn_id: "turn_" + session, created_at: "2026-12-03T10:00:00Z", age_seconds: 0, requires_approval: true, expires_at: null, is_expired: false, proposed_by: { principal_id: "owner", principal_type: "human", display_name: "Owner", subject: null, turn_id: null, key_id: null, issued_at: null, expires_at: null, state: "active" }, approved_by: null, machine_identity: null, executes_action: true, critical: false, resolved_by: null, queue_position: 1, queue_total: 1, target: "file.txt", source_title: "", background: false });
const detail = (session: string): Awaited<ReturnType<typeof api.approval>> => ({ approval: approval(session), arguments: { path: "file.txt", text: session }, diff: session + " diff", diff_path: "file.txt", preview_kind: "file_diff", metadata_only_notice: "", executes_on_approval: true, execution_evidence: {}, outside_repository: [], repository_folder: null });
afterEach(() => vi.restoreAllMocks());

it.each(["success", "failure"])("ignores a late approval-list %s after switching conversation", async (outcome) => {
  let session = "old";
  const pending = deferred<ApprovalView[]>();
  vi.spyOn(api, "approvals").mockReturnValueOnce(pending.promise).mockResolvedValueOnce([approval("current")]);
  vi.spyOn(api, "approval").mockResolvedValue(detail("current"));
  const review = new ApprovalReview(() => session, async () => {}, () => {});
  const old = review.load();
  session = "current";
  review.reset();
  await review.load();
  if (outcome === "success") pending.resolve([approval("old")]); else pending.reject(new Error("Old list failed"));
  await old;
  expect(review.approvals.map((item) => item.session_id)).toEqual(["current"]);
  expect(review.diffs.approval_current?.diff).toBe("current diff");
});

it("does not restore old diffs and metadata notices after a reset", async () => {
  let session = "old";
  const pending = deferred<Awaited<ReturnType<typeof api.approval>>>();
  vi.spyOn(api, "approvals").mockResolvedValueOnce([approval("old")]).mockResolvedValueOnce([approval("current")]);
  const loadDetail = vi.spyOn(api, "approval").mockReturnValueOnce(pending.promise).mockResolvedValueOnce(detail("current"));
  const review = new ApprovalReview(() => session, async () => {}, () => {});
  const old = review.load();
  await waitFor(() => expect(loadDetail).toHaveBeenCalledTimes(1));
  session = "current";
  review.reset();
  await review.load();
  pending.resolve({ ...detail("old"), executes_on_approval: false, metadata_only_notice: "Old permission warning" });
  await old;
  expect(Object.keys(review.diffs)).toEqual(["approval_current"]);
  expect(review.recordOnly).toEqual({});
});

it("does not resume an old decision into the selected conversation", async () => {
  let session = "old";
  const pending = deferred<Awaited<ReturnType<typeof api.resolveApproval>>>();
  vi.spyOn(api, "resolveApproval").mockReturnValueOnce(pending.promise);
  vi.spyOn(api, "approvals").mockResolvedValue([approval("current")]);
  vi.spyOn(api, "approval").mockResolvedValue(detail("current"));
  const resumed: string[] = [];
  const review = new ApprovalReview(() => session, async (id) => { resumed.push(id); }, () => {});
  const old = review.resolve(approval("old"), true);
  session = "current";
  review.reset();
  await review.load();
  pending.resolve({ approval_id: "approval_old", action_id: "action_old", status: "approved", executes_action: true, reason: "accepted", proposed_by: null, approved_by: null, machine_identity: null, resume: { resumable: true, session_id: "old", turn_id: "turn_old" } });
  await old;
  expect(resumed).toEqual([]);
  expect(review.notice).toBeNull();
  expect(review.approvals.map((item) => item.session_id)).toEqual(["current"]);
});

it("clears pending edits, hunk choices and notices on a fresh conversation", () => {
  const review = new ApprovalReview(() => "old", async () => {}, () => {});
  review.edits = { approval_old: "Old patch" };
  review.hunks = { approval_old: ["hunk1"] };
  review.notice = "Old outcome";
  review.busy = "approval_old";
  review.reset();
  expect(review.edits).toEqual({});
  expect(review.hunks).toEqual({});
  expect(review.notice).toBeNull();
  expect(review.busy).toBeNull();
});

it("still resumes an accepted decision in its owning conversation", async () => {
  vi.spyOn(api, "resolveApproval").mockResolvedValue({ approval_id: "approval_current", action_id: "action_current", status: "approved", executes_action: true, reason: "accepted", proposed_by: null, approved_by: null, machine_identity: null, resume: { resumable: true, session_id: "current", turn_id: "turn_current" } });
  vi.spyOn(api, "approvals").mockResolvedValue([]);
  const resumed: Array<{ id: string; outcome: string }> = [];
  const review = new ApprovalReview(() => "current", async (id, outcome) => { resumed.push({ id, outcome }); }, () => {});
  await review.resolve(approval("current"), true);
  expect(resumed).toEqual([{ id: "approval_current", outcome: "success" }]);
  expect(review.notice).toMatch(/Applied once/);
  expect(review.busy).toBeNull();
});

it("sends what to do instead with a no, and keeps a rule before the turn continues", async () => {
  const order: string[] = [];
  const resolve = vi.spyOn(api, "resolveApproval").mockImplementation(async () => {
    order.push("decided");
    return { approval_id: "approval_current", action_id: "action_current", status: "denied", executes_action: false, reason: "", proposed_by: null, approved_by: null, machine_identity: null, resume: { resumable: true, session_id: "current", turn_id: "turn_current" } };
  });
  vi.spyOn(api, "approvals").mockResolvedValue([]);
  const review = new ApprovalReview(() => "current", async () => { order.push("continues"); }, () => {});
  expect(await review.resolve(approval("current"), false, { feedback: "Use notes.md", kept: async () => { order.push("rule"); } })).toBe(true);
  expect(resolve).toHaveBeenCalledWith("approval_current", expect.objectContaining({ approve: false, feedback: "Use notes.md" }));
  expect(order).toEqual(["decided", "rule", "continues"]);
  expect(review.notice).toBe("Declined. Raiker has your note.");
});
