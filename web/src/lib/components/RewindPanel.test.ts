import { fireEvent, render, screen, waitFor } from "@testing-library/svelte";
import { afterEach, expect, it, vi } from "vitest";
import { api } from "../api";
import type { RestorePlan, RestoreRequestResult } from "../apiTypes";
import RewindPanel from "./RewindPanel.svelte";

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason: Error) => void;
  const promise = new Promise<T>((yes, no) => { resolve = yes; reject = no; });
  return { promise, resolve, reject };
}
const plan = (id: string): RestorePlan => ({ status: "restore_plan", checkpoint_id: id, session_id: "session_" + id, checkpoint_created_at: "2026-12-03T10:00:00Z", can_execute: true, requires_approval: true, files: [{ workspace_path: id + ".txt", op: "restore_content", pre_image_sha256: "old", pre_image_size: 1, current_sha256: "new", current_size: 1, changed: true, changed_by_other_principal: false }], restore_content_count: 1, delete_count: 0, skip_count: 0, changed_count: 1, touches_other_principal: false });
const requested = (id: string): RestoreRequestResult => ({ status: "approval_required", approval_id: "approval_" + id, action_id: "action_" + id, checkpoint_id: id, critical: false, executes_action: false, restore_content_count: 1, delete_count: 0, skip_count: 0 });
afterEach(() => vi.restoreAllMocks());

it.each(["success", "failure"])("keeps a stale restore-preview %s off the selected checkpoint", async (outcome) => {
  const old = deferred<RestorePlan>();
  const load = vi.spyOn(api, "checkpointRestorePlan").mockReturnValueOnce(old.promise).mockResolvedValueOnce(plan("current"));
  const view = render(RewindPanel, { checkpointId: "old", onclose: () => {} });
  await waitFor(() => expect(load).toHaveBeenCalledWith("old"));
  await view.rerender({ checkpointId: "current", onclose: () => {} });
  await screen.findByText("current.txt");
  if (outcome === "success") old.resolve(plan("old")); else old.reject(new Error("Old preview failed"));
  await waitFor(() => expect(screen.getByText("current.txt")).toBeInTheDocument());
  expect(screen.queryByText("old.txt")).not.toBeInTheDocument();
  expect(screen.queryByText("Preflight unavailable")).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Ask to restore" })).toBeDisabled();
});

it("recomputes the same checkpoint after closing without accepting its old preview", async () => {
  const old = deferred<RestorePlan>();
  const load = vi.spyOn(api, "checkpointRestorePlan").mockReturnValueOnce(old.promise).mockResolvedValueOnce({ ...plan("same"), files: [{ ...plan("same").files[0], workspace_path: "current.txt" }] });
  const view = render(RewindPanel, { checkpointId: "same", onclose: () => {} });
  await waitFor(() => expect(load).toHaveBeenCalledTimes(1));
  await view.rerender({ checkpointId: null, onclose: () => {} });
  await view.rerender({ checkpointId: "same", onclose: () => {} });
  await screen.findByText("current.txt");
  old.resolve(plan("same"));
  await waitFor(() => expect(screen.getByText("current.txt")).toBeInTheDocument());
  expect(screen.queryByText("same.txt")).not.toBeInTheDocument();
});

it.each(["success", "failure"])("keeps a stale restore-approval %s off the selected checkpoint", async (outcome) => {
  const old = deferred<RestoreRequestResult>();
  vi.spyOn(api, "checkpointRestorePlan").mockImplementation(async (id) => plan(id));
  const submit = vi.spyOn(api, "requestCheckpointRestore").mockReturnValueOnce(old.promise).mockResolvedValueOnce(requested("current"));
  const view = render(RewindPanel, { checkpointId: "old", onclose: () => {} });
  await fireEvent.click(await screen.findByRole("checkbox", { name: "I have read what this would change." }));
  await fireEvent.click(screen.getByRole("button", { name: "Ask to restore" }));
  await waitFor(() => expect(submit).toHaveBeenCalledWith("old"));
  await view.rerender({ checkpointId: "current", onclose: () => {} });
  await screen.findByText("current.txt");
  if (outcome === "success") old.resolve(requested("old")); else old.reject(new Error("Old request failed"));
  await waitFor(() => expect(screen.getByRole("button", { name: "Ask to restore" })).toBeDisabled());
  expect(screen.queryByText(/Raised as approval/)).not.toBeInTheDocument();
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  await fireEvent.click(screen.getByRole("checkbox", { name: "I have read what this would change." }));
  await fireEvent.click(screen.getByRole("button", { name: "Ask to restore" }));
  expect(await screen.findByText(/Raised as approval/)).toBeInTheDocument();
  expect(submit).toHaveBeenLastCalledWith("current");
});
