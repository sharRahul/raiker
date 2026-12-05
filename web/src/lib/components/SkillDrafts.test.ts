// 06 §2 — a drafted skill is edited, then published or rejected; neither happens on its own.
import { fireEvent, render, screen } from "@testing-library/svelte";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api, ApiError } from "../api";
import SkillDrafts from "./SkillDrafts.svelte";

afterEach(() => vi.restoreAllMocks());

const draft = {
  candidate_id: "skc_1", name: "weekly-status", description: "Drafted from a conversation: weekly status",
  body: "## When to use\nWeekly", session_id: "sess_a", turn_id: "turn_a", suggested_tools: ["read_file"],
  status: "proposed", skill_id: null, created_at: "2026-12-05T00:00:00Z",
};

describe("SkillDrafts", () => {
  it("publishes the edited draft and names that it grants no tool", async () => {
    vi.spyOn(api, "listSkillDrafts").mockResolvedValueOnce({ ok: true, drafts: [draft] }).mockResolvedValue({ ok: true, drafts: [] });
    const decide = vi.spyOn(api, "decideSkillDraft").mockResolvedValue({ ok: true, candidate_id: "skc_1", status: "published", skill_id: "skl_1" });
    render(SkillDrafts);
    expect(await screen.findByText(/used read_file/)).toBeInTheDocument();
    await fireEvent.input(screen.getByLabelText("Name"), { target: { value: "weekly-report" } });
    await fireEvent.click(screen.getByRole("button", { name: "Publish as skill" }));
    expect(decide).toHaveBeenCalledWith("skc_1", expect.objectContaining({ decision: "approved", name: "weekly-report" }));
    expect(await screen.findByText(/Published “weekly-report” in Skills\. It grants no tool\./)).toBeInTheDocument();
  });

  it("rejects without installing, and explains a name clash", async () => {
    vi.spyOn(api, "listSkillDrafts").mockResolvedValue({ ok: true, drafts: [draft] });
    const decide = vi.spyOn(api, "decideSkillDraft")
      .mockRejectedValueOnce(new ApiError(409, "skill_name_taken", "Request failed"))
      .mockResolvedValue({ ok: true, candidate_id: "skc_1", status: "rejected", skill_id: null });
    render(SkillDrafts);
    await fireEvent.click(await screen.findByRole("button", { name: "Publish as skill" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("already exists");
    await fireEvent.click(screen.getByRole("button", { name: "Reject" }));
    expect(decide).toHaveBeenLastCalledWith("skc_1", { decision: "rejected" });
    expect(await screen.findByText(/It was not installed/)).toBeInTheDocument();
  });
});
