import { fireEvent, render, screen, waitFor } from "@testing-library/svelte";
import { beforeEach, expect, it, vi } from "vitest";
import CloudTranscription from "./CloudTranscription.svelte";
import { api } from "../../api";
import type { SpeechRuntimeView } from "../../apiTypes";

const view = (overrides: Partial<SpeechRuntimeView> = {}): SpeechRuntimeView => ({
  endpoint: "", model: "", configured: false, effective: "unavailable",
  cloud_profile_id: "", cloud_model: "", cloud_label: "", ...overrides,
});

beforeEach(() => {
  vi.restoreAllMocks();
  vi.spyOn(api, "speechRuntime").mockResolvedValue({ runtime: view(), max_audio_bytes: 1 });
  vi.spyOn(api, "models").mockResolvedValue({
    profiles: [{ profile_id: "groq-hosted", connection_configured: true }],
  } as unknown as Awaited<ReturnType<typeof api.models>>);
});

it("is off by default and offers only connected services", async () => {
  render(CloudTranscription);
  expect(await screen.findByRole("radio", { name: /Off/ })).toBeChecked();
  expect(screen.getByRole("radio", { name: /Groq/ })).toBeEnabled();
  expect(screen.getByRole("radio", { name: /OpenAI/ })).toBeDisabled();
  expect(screen.getByText(/Not connected — add it under Models first/)).toBeInTheDocument();
});

it("saves the choice and says where audio now goes", async () => {
  const save = vi.spyOn(api, "saveSpeechRuntime").mockResolvedValue({
    runtime: view({ effective: "cloud", cloud_profile_id: "groq-hosted", cloud_label: "Groq" }), max_audio_bytes: 1,
  });
  render(CloudTranscription);
  await fireEvent.click(await screen.findByRole("radio", { name: /Groq/ }));
  expect(save).toHaveBeenCalledWith({ cloud_profile_id: "groq-hosted" });
  await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("sent to Groq"));
});
