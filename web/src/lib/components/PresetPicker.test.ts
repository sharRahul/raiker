// Choosing a preset is explicit and says which version the next turns use.
import { fireEvent, render, screen } from "@testing-library/svelte";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../api";
import PresetPicker from "./PresetPicker.svelte";

afterEach(() => vi.restoreAllMocks());

const preset = { preset_id: "pst_1", version: 2, project_id: "proj_a", name: "Reporting", persona_id: "per_1", model_profile: null, model: null, created_at: "" };

describe("PresetPicker", () => {
  it("switches the conversation and names the version", async () => {
    vi.spyOn(api, "presets").mockResolvedValue({ presets: [preset] });
    const set = vi.spyOn(api, "setSessionPreset").mockResolvedValue({ ok: true, session_id: "sess_a", preset });
    render(PresetPicker, { props: { projectId: "proj_a", sessionId: "sess_a" } });
    await screen.findByRole("option", { name: "Reporting" });
    await fireEvent.change(screen.getByLabelText("Preset"), { target: { value: "pst_1" } });
    expect(set).toHaveBeenCalledWith("sess_a", "pst_1");
    expect(await screen.findByText("Next turns use Reporting (version 2).")).toBeInTheDocument();
  });

  it("takes no room when there is nothing to choose or save", async () => {
    const read = vi.spyOn(api, "presets").mockResolvedValue({ presets: [] });
    render(PresetPicker, { props: { projectId: "proj_a", sessionId: null } });
    await vi.waitFor(() => expect(read).toHaveBeenCalled());
    await vi.waitFor(() => expect(screen.queryByLabelText("Preset")).toBeNull());
  });

  it("waits for a conversation before switching", async () => {
    vi.spyOn(api, "presets").mockResolvedValue({ presets: [preset] });
    const set = vi.spyOn(api, "setSessionPreset");
    render(PresetPicker, { props: { projectId: "proj_a", sessionId: null } });
    await screen.findByRole("option", { name: "Reporting" });
    await fireEvent.change(screen.getByLabelText("Preset"), { target: { value: "pst_1" } });
    expect(set).not.toHaveBeenCalled();
    expect(screen.getByRole("status")).toHaveTextContent("Send a first message");
  });
});
