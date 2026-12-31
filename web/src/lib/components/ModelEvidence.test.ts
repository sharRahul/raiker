import { fireEvent, render, screen, waitFor } from "@testing-library/svelte";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../api";
import type { ModelCapabilityCheck } from "../generated/apiContract";
import * as models from "../models.svelte";
import Host from "./ModelEvidenceHost.test.svelte";

const check = (over: Partial<ModelCapabilityCheck>): ModelCapabilityCheck =>
  ({ tested: false, reachable: null, chat: null, direct_read: null, native_tools: null, evidence: [], advice: [], checked_at: null, verified_at: null, ...over }) as ModelCapabilityCheck;

afterEach(() => vi.restoreAllMocks());

describe("ModelEvidence", () => {
  it("keeps a running test when the model list refreshes, and closes on an outside press", async () => {
    vi.spyOn(api, "modelCapabilityCheck").mockResolvedValue(check({}));
    vi.spyOn(api, "checkModelReadiness").mockRejectedValue(new Error("not asked here"));
    vi.spyOn(models, "refreshModels").mockResolvedValue(undefined as never);
    let finish: (value: ModelCapabilityCheck) => void = () => {};
    vi.spyOn(api, "runModelCapabilityCheck").mockReturnValue(new Promise((resolve) => { finish = resolve; }));
    render(Host);
    const panel = screen.getByTestId("model-evidence") as HTMLDetailsElement;
    panel.open = true;
    await fireEvent.click(screen.getByRole("button", { name: "Test this model" }));
    await fireEvent.click(screen.getByRole("button", { name: "refresh list" }));
    finish(check({ tested: true, reachable: true, chat: true, direct_read: true, native_tools: "verified" }));
    await waitFor(() => expect(panel).toHaveTextContent("Tools verified"));
    await fireEvent.pointerDown(document.body);
    expect(panel.open).toBe(false);
  });

  it("in the composer speaks only about a model that failed part of its test", async () => {
    const read = vi.spyOn(api, "modelCapabilityCheck").mockResolvedValue(check({}));
    const untested = render(Host, { problemOnly: true });
    await waitFor(() => expect(read).toHaveBeenCalled());
    expect(screen.queryByTestId("model-evidence-problem")).toBeNull();
    untested.unmount();
    read.mockResolvedValue(check({ tested: true, reachable: true, chat: true, direct_read: false, native_tools: "failed" }));
    render(Host, { problemOnly: true });
    expect(await screen.findByTestId("model-evidence-problem")).toHaveTextContent("Chat only");
  });
});
