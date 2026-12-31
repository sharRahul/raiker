/** Memory › Suggestions: one in focus, keys, bulk, undo and conflicts. */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/svelte";
import { beforeEach, describe, expect, it, vi } from "vitest";

const decide = vi.fn();
const together = vi.fn();
const reopen = vi.fn();
vi.mock("../api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../api")>();
  return { ...actual, api: { ...actual.api,
    decideMemoryProposal: (...args: unknown[]) => decide(...args),
    decideMemoryProposals: (...args: unknown[]) => together(...args),
    reopenMemoryProposal: (...args: unknown[]) => reopen(...args),
  } };
});

import { ApiError } from "../api";
import type { MemoryProposal } from "../apiTypes";
import MemoryReview from "./MemoryReview.svelte";

const item = (id: string, text: string, own: string | null = null): MemoryProposal => ({
  candidate_id: id, source_event_id: `evt_${id}`, memory_type: "project", scope: "global", text, sensitivity: "unknown",
  confidence: 0.7, decision: "deferred", created_at: "2026-12-29T00:00:00Z", similar_memory: null,
  source_session_id: "", source_turn_id: "", source_role: "assistant", own_decision: own,
});
const THREE = [item("a", "Use tabs."), item("b", "Deploys go out on Friday."), item("c", "Anna prefers email.")];

const onchanged = vi.fn();
const show = (proposals = THREE) => render(MemoryReview, { props: { proposals, onchanged } });
const area = () => screen.getByTestId("memory-review");
const card = () => screen.getByRole("group", { name: /^Suggestion \d+ of \d+$/ });
const press = (key: string, target: Element = card()) => fireEvent.keyDown(target, { key });

beforeEach(() => {
  decide.mockReset().mockImplementation((id: string, body: { decision: string }) =>
    Promise.resolve({ ok: true, candidate_id: id, decision: body.decision, memory_id: body.decision === "approved" ? `mem_${id}` : undefined }));
  together.mockReset().mockImplementation((_decision: string, items: { candidate_id: string }[]) => Promise.resolve({
    ok: true, results: items.map(({ candidate_id }) => ({ candidate_id, ok: true, reason_code: null, memory_id: `mem_${candidate_id}` })),
  }));
  reopen.mockReset().mockResolvedValue({ ok: true });
  onchanged.mockReset();
});

describe("MemoryReview", () => {
  it("shows one suggestion, and a decision moves on to the next with a count", async () => {
    show();
    expect(screen.getByText("Use tabs.")).toBeInTheDocument();
    expect(screen.queryByText("Deploys go out on Friday.")).toBeNull();
    await press("k");
    await waitFor(() => expect(screen.getByText("Deploys go out on Friday.")).toBeInTheDocument());
    expect(decide).toHaveBeenCalledWith("a", expect.objectContaining({ decision: "approved", expected_decision: "deferred" }));
    expect(area()).toHaveTextContent("1 of 2 · 1 kept, 0 dismissed");
    await waitFor(() => expect(card()).toHaveFocus());
    await press("X");
    await waitFor(() => expect(screen.getByText("Anna prefers email.")).toBeInTheDocument());
    expect(decide).toHaveBeenLastCalledWith("b", expect.objectContaining({ decision: "rejected" }));
    expect(onchanged).toHaveBeenCalledTimes(2);
  });

  it("moves with the arrow keys and stops at the ends", async () => {
    show();
    await press("ArrowUp");
    expect(area()).toHaveTextContent("1 of 3");
    await press("ArrowDown");
    await press("ArrowDown");
    await press("ArrowDown");
    expect(area()).toHaveTextContent("3 of 3");
    expect(decide).not.toHaveBeenCalled();
  });

  it("ignores its keys while typing, outside itself, held down, or with a modifier", async () => {
    show();
    await fireEvent.keyDown(document.body, { key: "k" });
    await fireEvent.keyDown(card(), { key: "k", metaKey: true });
    await fireEvent.keyDown(card(), { key: "k", ctrlKey: true });
    await fireEvent.keyDown(card(), { key: "k", repeat: true });
    await press("e");
    const field = await screen.findByRole("textbox", { name: "Edit suggested memory" });
    await waitFor(() => expect(field).toHaveFocus());
    for (const key of ["k", "x", "u", "s", "ArrowDown"]) await press(key, field);
    // Nor from a button beside the open field.
    await press("k", screen.getByRole("button", { name: "Cancel" }));
    expect(decide).not.toHaveBeenCalled();
    await press("Escape", field);
    await waitFor(() => expect(screen.queryByRole("textbox")).toBeNull());
    expect(screen.getByText("Use tabs.")).toBeInTheDocument();
  });

  it("keeps the owner's wording", async () => {
    show();
    await fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    await fireEvent.input(await screen.findByRole("textbox"), { target: { value: "Use tabs in Go." } });
    await fireEvent.click(screen.getByRole("button", { name: "Keep this version" }));
    await waitFor(() => expect(decide).toHaveBeenCalledWith("a", expect.objectContaining({ edited_text: "Use tabs in Go." })));
  });

  it("keeps only the ticked ones together, and leaves a sensitive one waiting", async () => {
    show([THREE[0], item("p", "Anna's phone is on file.", "personal"), THREE[1], THREE[2]]);
    expect(screen.queryByRole("button", { name: /all/i })).toBeNull();
    for (let i = 0; i < 3; i += 1) { await press("s"); await press("ArrowDown"); }
    const bulk = within(screen.getByRole("group", { name: "Selected suggestions" }));
    expect(screen.getByRole("group", { name: "Selected suggestions" })).toHaveTextContent("1 can only be kept one at a time");
    await fireEvent.click(bulk.getByRole("button", { name: "Keep selected (2)" }));
    await waitFor(() => expect(area()).toHaveTextContent("Kept 2."));
    expect(decide).not.toHaveBeenCalled();
    expect(together).toHaveBeenCalledOnce();
    expect(together).toHaveBeenCalledWith("approved", [expect.objectContaining({ candidate_id: "a" }), expect.objectContaining({ candidate_id: "b" })]);
    expect(area()).toHaveTextContent("of 2");
  });

  it("keeps what was answered for when some of a batch is refused, and undoes only that", async () => {
    together.mockResolvedValue({ ok: true, results: [
      { candidate_id: "a", ok: true, reason_code: null, memory_id: "mem_a" },
      { candidate_id: "b", ok: false, reason_code: "stale_memory_proposal", memory_id: null },
    ] });
    show();
    await press("s"); await press("ArrowDown"); await press("s");
    await fireEvent.click(screen.getByRole("button", { name: "Keep selected (2)" }));
    await waitFor(() => expect(area()).toHaveTextContent("Kept 1. 1 still waiting."));
    expect(area()).toHaveTextContent("decided somewhere else");
    await fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    await waitFor(() => expect(reopen).toHaveBeenCalledOnce());
    expect(reopen).toHaveBeenCalledWith("a", { expected_decision: "approved", memory_id: "mem_a" });
  });

  it("sends a long selection fifty at a time", async () => {
    show(Array.from({ length: 51 }, (_, n) => item(`n${n}`, `Fact ${n}.`)));
    for (let n = 0; n < 51; n += 1) { await press("s"); await press("ArrowDown"); }
    await fireEvent.click(screen.getByRole("button", { name: "Dismiss selected (51)" }));
    await waitFor(() => expect(area()).toHaveTextContent("Dismissed 51."));
    expect(together.mock.calls.map(([, items]) => items.length)).toEqual([50, 1]);
  });

  it("treats a reason it does not know, or none at all, as needing its own decision", async () => {
    const unread = { ...item("m", "No reason sent."), own_decision: undefined } as unknown as MemoryProposal;
    show([item("n", "Something new.", "a_reason_added_later"), unread]);
    await press("s");
    await press("ArrowDown");
    await press("s");
    expect(screen.getByRole("button", { name: "Keep selected (0)" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Dismiss selected (2)" })).toBeEnabled();
  });

  it("undoes the last decision, one step at a time", async () => {
    show();
    await press("k");
    await waitFor(() => expect(area()).toHaveTextContent("1 of 2"));
    await waitFor(() => expect(card()).toHaveFocus());
    await press("x");
    await waitFor(() => expect(area()).toHaveTextContent("1 kept, 1 dismissed"));
    await waitFor(() => expect(card()).toHaveFocus());
    await press("u");
    await waitFor(() => expect(screen.getByText("Deploys go out on Friday.")).toBeInTheDocument());
    expect(reopen).toHaveBeenLastCalledWith("b", { expected_decision: "rejected", memory_id: null });
    await fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    await waitFor(() => expect(screen.getByText("Use tabs.")).toBeInTheDocument());
    expect(reopen).toHaveBeenLastCalledWith("a", { expected_decision: "approved", memory_id: "mem_a" });
    expect(screen.queryByRole("button", { name: "Undo" })).toBeNull();
    expect(area()).toHaveTextContent("1 of 3");
  });

  it("still offers Undo after the last suggestion", async () => {
    show([THREE[0]]);
    await press("k");
    expect(await screen.findByText("Every suggestion here has a decision.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Undo" })).toBeEnabled();
  });

  it("says when a suggestion was decided elsewhere, and reads the list again", async () => {
    decide.mockRejectedValueOnce(new ApiError(409, "stale_memory_proposal", "stale_memory_proposal"));
    show();
    await press("k");
    expect(await screen.findByRole("alert")).toHaveTextContent("decided somewhere else");
    expect(area()).not.toHaveTextContent("kept");
    expect(onchanged).toHaveBeenCalled();
  });

  it("says why a memory changed since cannot be undone", async () => {
    reopen.mockRejectedValueOnce(new ApiError(409, "memory_changed_since_decision", "memory_changed_since_decision"));
    show();
    await press("k");
    await fireEvent.click(await screen.findByRole("button", { name: "Undo" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("changed after you kept it");
    expect(screen.queryByText("Use tabs.")).toBeNull();
  });
});
