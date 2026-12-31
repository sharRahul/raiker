import { afterEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/svelte";
import { api } from "../api";
import ProfileChip from "./ProfileChip.svelte";

afterEach(() => vi.restoreAllMocks());

describe("ProfileChip (RU-09)", () => {
  it("names the mode, and Ask first makes the conversation Careful (item 4)", async () => {
    vi.spyOn(api, "composerApprovalMode").mockResolvedValue({ approval_mode: "manual" } as never);
    const onchange = vi.fn();
    render(ProfileChip, { props: { profile: "standard", onchange } });
    const chip = await screen.findByRole("button", { name: /without asking: Ask first$/ });
    expect(chip.textContent).toContain("Ask first");
    await waitFor(() => expect(onchange).toHaveBeenCalledWith("careful"));
  });

  it("any other mode follows your permissions and your limits", async () => {
    vi.spyOn(api, "composerApprovalMode").mockResolvedValue({ approval_mode: "accept_edits" } as never);
    const onchange = vi.fn();
    render(ProfileChip, { props: { profile: "standard", onchange } });
    await screen.findByRole("button", { name: /without asking: Accept edits$/ });
    await waitFor(() => expect(onchange).toHaveBeenCalledWith("within_limits"));
  });

  it("claims no mode before it has read one, or when it cannot", async () => {
    let fail: (reason: Error) => void = () => {};
    vi.spyOn(api, "composerApprovalMode").mockReturnValue(new Promise((_, reject) => (fail = reject)) as never);
    render(ProfileChip, { props: { profile: "standard" } });
    expect(screen.getByRole("button", { name: /without asking: Checking mode…$/ })).toBeInTheDocument();
    fail(new Error("offline"));
    expect(await screen.findByRole("button", { name: /without asking: Mode not confirmed$/ })).toBeInTheDocument();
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

  const saved = (mode: string) =>
    vi.spyOn(api, "composerApprovalMode").mockResolvedValue({ approval_mode: mode } as never);
  const sandboxIs = (ready: boolean) =>
    vi.spyOn(api, "commandSandbox").mockResolvedValue({ enforced: ready, applies: false, native_ready: ready } as never);

  it("names the sandbox only while it is enforced", async () => {
    saved("sandbox");
    sandboxIs(true);
    render(ProfileChip, { props: { profile: "standard" } });
    expect(await screen.findByRole("button", { name: /without asking: Work in the sandbox$/ })).toBeInTheDocument();
  });

  it("says Ask first, and why, when the saved sandbox mode has no sandbox", async () => {
    saved("sandbox");
    sandboxIs(false);
    render(ProfileChip, { props: { profile: "standard" } });
    (await screen.findByRole("button", { name: /without asking: Ask first$/ })).click();
    expect(await screen.findByText(/command sandbox is not set up/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Set it up" })).toHaveAttribute("href", "#/settings?tab=security");
    expect(screen.getByRole("radio", { name: /Work in the sandbox/ })).toHaveAttribute("aria-checked", "true");
  });

  it("does not offer the sandbox from another mode until it is set up", async () => {
    saved("manual");
    sandboxIs(false);
    render(ProfileChip, { props: { profile: "careful" } });
    (await screen.findByRole("button", { name: /without asking: Ask first$/ })).click();
    await waitFor(() => expect(screen.getByRole("radio", { name: /Work in the sandbox/ })).toBeDisabled());
  });

  it("does not promise the sandbox when it could not be checked", async () => {
    saved("sandbox");
    vi.spyOn(api, "commandSandbox").mockRejectedValue(new Error("offline"));
    render(ProfileChip, { props: { profile: "standard" } });
    expect(await screen.findByRole("button", { name: /without asking: Sandbox not confirmed$/ })).toBeInTheDocument();
  });
});
