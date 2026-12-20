/**
 * QUI-P02 — the conversation profile follows the composer mode: under
 * "Ask before changes" every change asks (a per-turn override that only
 * tightens); looser modes send no ask overrides.
 */
import { fireEvent, render, screen, waitFor } from "@testing-library/svelte";
import { afterEach, describe, expect, it, vi } from "vitest";
import { stubFetch } from "../test-helpers";
import { resetModels } from "../models.svelte";

const streamPromptMock = vi.hoisted(() => vi.fn());
vi.mock("../api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../api")>();
  return { ...actual, streamPrompt: streamPromptMock };
});

import ChatView from "./ChatView.svelte";

afterEach(() => {
  vi.unstubAllGlobals();
  streamPromptMock.mockReset();
  resetModels();
});

const READY_PROFILE = {
  profile_id: "test-ready",
  provider: "ollama",
  model: "test-model",
  selected: true,
  ready: true,
  readiness_state: "ready",
};

const GATES = [
  { capability: "file_write_execution", side_effect: "reversible" },
  { capability: "web_fetch_runtime", side_effect: "read" },
  { capability: "connector_write_runtime", side_effect: "external" },
];

function routes() {
  return {
    "GET /api/models": { profiles: [READY_PROFILE], chat_profiles: [READY_PROFILE] },
    "GET /api/settings": { settings: {}, status: { vault: "ok", mfa_enrolled: false, username: "owner" } },
    "GET /api/capability-gates": GATES,
    "GET /api/settings/composer-approval-mode": { approval_mode: "manual" },
  };
}

async function send(text: string) {
  await fireEvent.input(screen.getByLabelText("Prompt"), { target: { value: text } });
  await fireEvent.click(screen.getByRole("button", { name: "Send" }));
}

describe("ChatView — the mode decides the conversation's profile", () => {
  it("asks before every change under Ask before changes, leaving reads alone", async () => {
    stubFetch(routes());
    render(ChatView, {});
    expect(await screen.findByRole("button", { name: /without asking: Ask before changes/ })).toBeInTheDocument();
    await waitFor(async () => {
      streamPromptMock.mockClear();
      await send("Tidy my notes");
      expect(streamPromptMock).toHaveBeenCalled();
      expect(streamPromptMock.mock.calls[0][0].capability_modes).toEqual({
        file_write_execution: "ask",
        connector_write_runtime: "ask",
      });
    });
  });

  it("sends no ask override under a looser mode", async () => {
    stubFetch({ ...routes(), "GET /api/settings/composer-approval-mode": { approval_mode: "accept_edits" } });
    render(ChatView, {});
    await screen.findByRole("button", { name: /without asking:/ });
    await waitFor(async () => {
      streamPromptMock.mockClear();
      await send("Hello");
      expect(streamPromptMock).toHaveBeenCalled();
    });
    const modes = streamPromptMock.mock.calls[0][0].capability_modes ?? {};
    expect(Object.values(modes)).not.toContain("ask");
  });
});
