import { afterEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, within } from "@testing-library/svelte";
import { api } from "../api";
import CheckRaiker from "./CheckRaiker.svelte";

afterEach(() => vi.restoreAllMocks());

function stub(over: { ready?: boolean; filesOn?: boolean; failing?: boolean } = {}) {
  vi.spyOn(api, "verifySetup").mockResolvedValue({
    ok: true, failed: [],
    checks: [{ id: "store", label: "Encrypted store", state: "pass", detail: "Opens.", remedy: "", mandatory: true, data: {} }],
  } as never);
  if (over.failing) vi.spyOn(api, "setupSystem").mockRejectedValue(new Error("down"));
  else vi.spyOn(api, "setupSystem").mockResolvedValue({ checks: [{ id: "memory", label: "Memory", state: "pass", detail: "16 GB.", remedy: "", mandatory: true, data: {} }] } as never);
  vi.spyOn(api, "models").mockResolvedValue({ profiles: [] } as never);
  vi.spyOn(api, "setup").mockResolvedValue({ selected_profile_id: "openai-hosted", selected_model: "gpt-x" } as never);
  vi.spyOn(api, "checkModelReadiness").mockResolvedValue({
    ready: over.ready ?? true, model: "gpt-x", summary: "Unreachable", remediation: "Check the key in Models.",
  } as never);
  vi.spyOn(api, "capabilityGate").mockResolvedValue({
    capability: "file_write_execution", state: over.filesOn === false ? "disabled" : "enabled_policy_gated",
    allowed_transitions: ["enabled_policy_gated"], can_current_principal_change: true, decision_mode: "ask",
  } as never);
  vi.spyOn(api, "commandSandbox").mockResolvedValue({ enforced: true, applies: false, native_ready: true } as never);
}

describe("CheckRaiker (B5)", () => {
  it("runs every check in one go and says when all is well", async () => {
    stub();
    render(CheckRaiker);
    await fireEvent.click(screen.getByRole("button", { name: "Check Raiker" }));
    expect(await screen.findByText("Everything works.")).toBeInTheDocument();
    const list = screen.getByRole("list", { name: "Check results" });
    for (const label of ["Encrypted store", "Memory", "Default model: gpt-x", "File editing", "Command sandbox"]) {
      expect(within(list).getByText(label)).toBeInTheDocument();
    }
  });

  it("finishes when two checks share an id (live: it stayed on Checking…)", async () => {
    stub();
    vi.spyOn(api, "setupSystem").mockResolvedValue({ checks: [{ id: "store", label: "Disk", state: "pass", detail: "Free.", remedy: "", mandatory: true, data: {} }] } as never);
    render(CheckRaiker);
    await fireEvent.click(screen.getByRole("button", { name: "Check Raiker" }));
    expect(await screen.findByText("Everything works.")).toBeInTheDocument();
    expect(screen.getByText("Disk")).toBeInTheDocument();
  });
  it("gives each problem one fix, and a check that cannot run says so", async () => {
    stub({ ready: false, filesOn: false, failing: true });
    render(CheckRaiker);
    await fireEvent.click(screen.getByRole("button", { name: "Check Raiker" }));
    expect(await screen.findByText("3 things to fix.")).toBeInTheDocument();
    expect(screen.getByText("Check the key in Models.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Fix in Models" })).toHaveAttribute("href", "#/models");
    expect(screen.getByRole("button", { name: /^Turn on / })).toBeInTheDocument();
    expect(screen.getByText("This check could not run.")).toBeInTheDocument();
  });
  it("checks the model in use, not setup's first choice", async () => {
    stub();
    vi.spyOn(api, "models").mockResolvedValue({
      profiles: [{ profile_id: "openai-hosted", model: "gpt-mini", selected: true }],
    } as never);
    const check = vi.spyOn(api, "checkModelReadiness");
    render(CheckRaiker);
    await fireEvent.click(screen.getByRole("button", { name: "Check Raiker" }));
    await screen.findByText("Everything works.");
    expect(check).toHaveBeenCalledWith("openai-hosted", "gpt-mini");
  });

  it("switches to another model that answers, in place (item 8)", async () => {
    stub();
    vi.spyOn(api, "models").mockResolvedValue({ profiles: [
      { profile_id: "openai-hosted", model: "gpt-x", ready: true, selected: true },
      { profile_id: "local", model: "llama", ready: true, selected: false },
    ] } as never);
    const check = vi.spyOn(api, "checkModelReadiness").mockImplementation(async (_profile, model) =>
      ({ ready: model === "llama", model, summary: "Unreachable", remediation: "Check the key." }) as never);
    const select = vi.spyOn(api, "selectModel").mockResolvedValue({} as never);
    render(CheckRaiker);
    await fireEvent.click(screen.getByRole("button", { name: "Check Raiker" }));
    await fireEvent.click(await screen.findByRole("button", { name: "Use a model that answers" }));
    await vi.waitFor(() => expect(select).toHaveBeenCalledWith("local", "llama"));
    expect(check).toHaveBeenCalledWith("local", "llama");
  });
});
