// Review 07 §2 — teaching Raiker on purpose: edit, scope, expiry, and an
// honest "Remembered" only once the saved memory's receipt comes back.
import { fireEvent, render, screen } from "@testing-library/svelte";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../api";
import RememberThis from "./RememberThis.svelte";

afterEach(() => vi.restoreAllMocks());

const props = { sessionId: "sess_1", turnId: "turn_1", text: "Call me Sam.", onclose: vi.fn() };

describe("RememberThis", () => {
  it("saves the edited fact with the chosen scope and expiry, then says so", async () => {
    const propose = vi.spyOn(api, "proposeCorrectionMemory").mockResolvedValue({
      ok: true, candidate_id: "cand_1", text: "Call me Sam, not Samuel.", similar_memory: null,
    });
    const decide = vi.spyOn(api, "decideMemoryProposal").mockResolvedValue({
      ok: true, candidate_id: "cand_1", decision: "approved", memory_id: "mem_9",
    });
    const expiry = vi.spyOn(api, "setMemoryExpiry").mockResolvedValue({} as never);
    render(RememberThis, { props });

    await fireEvent.input(screen.getByRole("textbox"), { target: { value: "Call me Sam, not Samuel." } });
    await fireEvent.click(screen.getByLabelText("This project only"));
    await fireEvent.change(screen.getByRole("combobox"), { target: { value: "week" } });
    await fireEvent.click(screen.getByRole("button", { name: "Remember" }));

    expect(await screen.findByText(/Remembered\. The next answer uses it/)).toBeInTheDocument();
    expect(propose).toHaveBeenCalledWith({
      text: "Call me Sam, not Samuel.", session_id: "sess_1", turn_id: "turn_1", scope: "project",
    });
    expect(decide).toHaveBeenCalledWith("cand_1", { decision: "approved", expected_decision: "deferred" });
    expect(expiry).toHaveBeenCalledWith("mem_9", expect.any(String));
  });

  it("does not claim it was remembered when the decision names no saved memory", async () => {
    vi.spyOn(api, "proposeCorrectionMemory").mockResolvedValue({
      ok: true, candidate_id: "cand_1", text: "Call me Sam.", similar_memory: null,
    });
    vi.spyOn(api, "decideMemoryProposal").mockResolvedValue({ ok: true, candidate_id: "cand_1", decision: "approved" });
    render(RememberThis, { props });
    await fireEvent.click(screen.getByRole("button", { name: "Remember" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/not remembered/i);
    expect(screen.queryByText(/Remembered\./)).toBeNull();
  });

  it("asks before saving a fact close to one already remembered, and can replace it", async () => {
    vi.spyOn(api, "proposeCorrectionMemory").mockResolvedValue({
      ok: true, candidate_id: "cand_1", text: "Call me Sam.",
      similar_memory: { memory_id: "mem_old", text: "Call me Samuel.", similarity: 0.9, basis: "words" },
    });
    const decide = vi.spyOn(api, "decideMemoryProposal").mockResolvedValue({
      ok: true, candidate_id: "cand_1", decision: "rejected",
    });
    const correct = vi.spyOn(api, "correctMemory").mockResolvedValue({} as never);
    render(RememberThis, { props });
    await fireEvent.click(screen.getByRole("button", { name: "Remember" }));

    expect(await screen.findByText("Call me Samuel.")).toBeInTheDocument();
    await fireEvent.click(screen.getByRole("button", { name: "Replace it" }));
    expect(await screen.findByText(/Remembered\./)).toBeInTheDocument();
    expect(correct).toHaveBeenCalledWith("mem_old", "Call me Sam.", expect.any(String));
    expect(decide).toHaveBeenCalledWith("cand_1", expect.objectContaining({ decision: "rejected" }));
  });
});
