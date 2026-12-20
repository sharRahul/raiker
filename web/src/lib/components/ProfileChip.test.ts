import { afterEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/svelte";
import { api } from "../api";
import ProfileChip from "./ProfileChip.svelte";

afterEach(() => vi.restoreAllMocks());

describe("ProfileChip (RU-09)", () => {
  it("names the mode, and Ask before changes makes the conversation Careful (item 4)", async () => {
    vi.spyOn(api, "composerApprovalMode").mockResolvedValue({ approval_mode: "manual" } as never);
    const onchange = vi.fn();
    render(ProfileChip, { props: { profile: "standard", onchange } });
    const chip = await screen.findByRole("button", { name: /without asking: Ask before changes$/ });
    expect(chip.textContent).toContain("Ask before changes");
    await waitFor(() => expect(onchange).toHaveBeenCalledWith("careful"));
  });

  it("any other mode follows your permissions and your limits", async () => {
    vi.spyOn(api, "composerApprovalMode").mockResolvedValue({ approval_mode: "accept_edits" } as never);
    const onchange = vi.fn();
    render(ProfileChip, { props: { profile: "standard", onchange } });
    await screen.findByRole("button", { name: /without asking: Accept edits$/ });
    await waitFor(() => expect(onchange).toHaveBeenCalledWith("within_limits"));
  });

  it("has no second safety control in its menu", async () => {
    vi.spyOn(api, "composerApprovalMode").mockResolvedValue({ approval_mode: "manual" } as never);
    render(ProfileChip, { props: { profile: "careful" } });
    (await screen.findByRole("button", { name: /without asking/ })).click();
    await screen.findByRole("radiogroup", { name: "Mode" });
    expect(screen.queryByRole("radiogroup", { name: "Profile" })).toBeNull();
  });

  it("switches the mode from the one menu (B1)", async () => {
    vi.spyOn(api, "composerApprovalMode").mockResolvedValue({ approval_mode: "manual" } as never);
    vi.spyOn(api, "capabilityGates").mockResolvedValue([]);
    const set = vi.spyOn(api, "setComposerApprovalMode").mockResolvedValue({ approval_mode: "accept_edits" } as never);
    render(ProfileChip, { props: { profile: "standard" } });
    await waitFor(() => expect(api.composerApprovalMode).toHaveBeenCalled());
    (await screen.findByRole("button", { name: /without asking/ })).click();
    const menu = await screen.findByRole("radiogroup", { name: "Mode" });
    expect(menu.querySelectorAll("[role=radio]")).toHaveLength(4);
    screen.getByRole("radio", { name: /Accept edits/ }).click();
    await waitFor(() => expect(set).toHaveBeenCalledWith("accept_edits"));
    await waitFor(() => expect(screen.getByRole("button", { name: /without asking/ }).textContent).toContain("Accept edits"));
  });
});
