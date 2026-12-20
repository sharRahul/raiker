import { afterEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/svelte";
import { api } from "../api";
import GateTurnOn from "./GateTurnOn.svelte";

afterEach(() => vi.restoreAllMocks());

const off = { capability: "file_write_execution", state: "disabled", allowed_transitions: ["enabled_policy_gated"], decision_mode: "ask", can_current_principal_change: true };

describe("GateTurnOn (B4)", () => {
  it("turns the switch on in place, after a confirmation, and nothing else", async () => {
    vi.spyOn(api, "capabilityGate").mockResolvedValue(off as never);
    const set = vi.spyOn(api, "setCapabilityState").mockResolvedValue({} as never);
    render(GateTurnOn, { props: { capability: "file_write_execution" } });
    await fireEvent.click(screen.getByRole("button", { name: /^Turn on / }));
    expect(set).not.toHaveBeenCalled();
    expect(await screen.findByText(/Changes still ask you first/)).toBeInTheDocument();
    await fireEvent.click(screen.getByRole("button", { name: "Turn on" }));
    expect(set).toHaveBeenCalledWith("file_write_execution", expect.objectContaining({ target_state: "enabled_policy_gated" }));
    expect(set.mock.calls[0][1]).not.toHaveProperty("confirmation_token");
    expect(await screen.findByText(/is on\. Ask again to retry/)).toBeInTheDocument();
  });

  it("sends a switch that needs a typed confirmation to Permissions", async () => {
    vi.spyOn(api, "capabilityGate").mockResolvedValue({ ...off, requires_human_confirmation: true } as never);
    const set = vi.spyOn(api, "setCapabilityState");
    render(GateTurnOn, { props: { capability: "file_write_execution" } });
    await fireEvent.click(screen.getByRole("button", { name: /^Turn on / }));
    expect(await screen.findByRole("link", { name: "Turn it on in Permissions" })).toHaveAttribute(
      "href",
      "#/capabilities?item=file_write_execution",
    );
    expect(set).not.toHaveBeenCalled();
  });
});
