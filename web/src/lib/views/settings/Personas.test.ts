/**
 * ADR-0005 — Settings › Personalisation › Personas.
 */
import { fireEvent, render, screen, waitFor } from "@testing-library/svelte";
import { beforeEach, describe, expect, it, vi } from "vitest";

const listPersonas = vi.fn();
const createPersona = vi.fn();
const getModels = vi.fn();
vi.mock("../../api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../api")>();
  return {
    ...actual,
    api: {
      ...actual.api,
      personas: () => listPersonas(),
      createPersona: (body: unknown) => createPersona(body),
      updatePersona: vi.fn(),
      deletePersona: vi.fn(),
      models: () => getModels(),
    },
  };
});

import Personas from "./Personas.svelte";

const FAMILIES = [
  { family: "files", label: "Files" },
  { family: "web", label: "Web" },
];

describe("Personas", () => {
  beforeEach(() => {
    listPersonas.mockReset();
    createPersona.mockReset();
    getModels.mockReset();
    getModels.mockResolvedValue({ chat_profiles: [], profiles: [] });
    HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) { this.setAttribute("open", ""); };
  });

  it("lists each persona with what it may use", async () => {
    listPersonas.mockResolvedValue({
      families: FAMILIES,
      personas: [{
        persona_id: "persona_1", name: "DataAnalyst", description: "Reads numbers", instructions: "x",
        model_profile: null, model: null, tool_ceiling: ["files"], instructions_sha256: "a",
        created_at: "t", updated_at: "t",
      }],
    });
    render(Personas);
    expect(await screen.findByText("@DataAnalyst")).toBeInTheDocument();
    expect(screen.getByText("Reads numbers")).toBeInTheDocument();
    expect(screen.getByText("Files")).toBeInTheDocument();
  });

  it("adds a persona that keeps only the families chosen", async () => {
    listPersonas.mockResolvedValue({ families: FAMILIES, personas: [] });
    createPersona.mockResolvedValue({});
    render(Personas);
    await fireEvent.click(await screen.findByRole("button", { name: "Add persona" }));
    await fireEvent.input(screen.getByPlaceholderText("DataAnalyst"), { target: { value: "@Copywriter" } });
    await fireEvent.input(screen.getByPlaceholderText(/Lead with the figures/), { target: { value: "Write warmly." } });
    await fireEvent.click(screen.getByLabelText("Only some tools"));
    await fireEvent.click(screen.getByLabelText("Files"));
    await fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(createPersona).toHaveBeenCalled());
    expect(createPersona.mock.calls[0][0]).toMatchObject({
      name: "Copywriter", instructions: "Write warmly.", tool_ceiling: ["web"],
    });
  });

  it("saves the default model chosen in the form", async () => {
    listPersonas.mockResolvedValue({ families: FAMILIES, personas: [] });
    const profile = { profile_id: "ollama_local", model: "qwen3.5:9b", connection_label: "Ollama", display_name: "Ollama" };
    getModels.mockResolvedValue({ chat_profiles: [profile, { ...profile, profile_id: "openai_compatible", model: "<model>" }], profiles: [profile] });
    createPersona.mockResolvedValue({});
    render(Personas);
    await fireEvent.click(await screen.findByRole("button", { name: "Add persona" }));
    await fireEvent.input(screen.getByPlaceholderText("DataAnalyst"), { target: { value: "Analyst" } });
    await fireEvent.input(screen.getByPlaceholderText(/Lead with the figures/), { target: { value: "Be exact." } });
    const select = screen.getByLabelText("Model") as HTMLSelectElement;
    // A placeholder profile is not a model the persona can name.
    expect(select.options).toHaveLength(2);
    await fireEvent.change(select, { target: { value: select.options[1].value } });
    await fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(createPersona).toHaveBeenCalled());
    expect(createPersona.mock.calls[0][0]).toMatchObject({ model_profile: "ollama_local", model: "qwen3.5:9b" });
  });

  it("keeps following the turn's model when none is chosen", async () => {
    listPersonas.mockResolvedValue({ families: FAMILIES, personas: [] });
    createPersona.mockResolvedValue({});
    render(Personas);
    await fireEvent.click(await screen.findByRole("button", { name: "Add persona" }));
    await fireEvent.input(screen.getByPlaceholderText("DataAnalyst"), { target: { value: "Plain" } });
    await fireEvent.input(screen.getByPlaceholderText(/Lead with the figures/), { target: { value: "Short." } });
    await fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(createPersona).toHaveBeenCalled());
    expect(createPersona.mock.calls[0][0]).toMatchObject({ model_profile: null, model: null });
  });

  it("says what failed when the list cannot be read", async () => {
    listPersonas.mockRejectedValue(new Error("down"));
    render(Personas);
    expect(await screen.findByRole("alert")).toHaveTextContent("Your personas could not be read");
  });
});

describe("Personas — Save as persona from a turn", () => {
  it("opens the form with the turn's request as instructions", async () => {
    const { requestPersonaDraft } = await import("../../personaHandoff");
    listPersonas.mockResolvedValue({ families: FAMILIES, personas: [] });
    getModels.mockResolvedValue({ chat_profiles: [], profiles: [] });
    HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) { this.setAttribute("open", ""); };
    requestPersonaDraft({ instructions: "  Summarise each paper in three bullets.  " });
    render(Personas);
    const field = (await screen.findByPlaceholderText(/Lead with the figures/)) as HTMLTextAreaElement;
    expect(field.value).toBe("Summarise each paper in three bullets.");
    expect(createPersona).not.toHaveBeenCalled();
  });

  it("keeps the draft through a failed load and opens it on Retry", async () => {
    const { requestPersonaDraft } = await import("../../personaHandoff");
    listPersonas.mockReset();
    listPersonas.mockRejectedValueOnce(new Error("offline")).mockResolvedValue({ families: FAMILIES, personas: [] });
    requestPersonaDraft({ instructions: "Answer in French." });
    render(Personas);
    await fireEvent.click(await screen.findByRole("button", { name: "Retry" }));
    const field = (await screen.findByPlaceholderText(/Lead with the figures/)) as HTMLTextAreaElement;
    expect(field.value).toBe("Answer in French.");
  });
});
