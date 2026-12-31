// A decision made while a reopened Build conversation is still replaying its
// waiting turn: the continuation is kept, and no empty row is added.
import { fireEvent, render, screen, waitFor } from "@testing-library/svelte";
import { afterEach, expect, it, vi } from "vitest";
import type { StreamEvent } from "../apiTypes";
import { stubFetch } from "../test-helpers";
import { resetModels } from "../models.svelte";

const followMock = vi.hoisted(() => vi.fn());
const resumeMock = vi.hoisted(() => vi.fn());
vi.mock("../api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../api")>();
  return { ...actual, followLiveTurn: followMock, streamResumeAfterApproval: resumeMock };
});

import { api } from "../api";
import BuildView from "./BuildView.svelte";

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  followMock.mockReset();
  resumeMock.mockReset();
  resetModels();
});

const PROFILE = {
  profile_id: "test-ready", provider: "ollama", model: "test-model",
  selected: true, configured: true, ready: true, readiness_state: "ready",
};

const answer = (status: string, message: string) => ({
  kind: "final", text: "", event_type: "", payload: {}, session_id: "sess_live", turn_id: "turn_live",
  response: {
    request_id: "r", session_id: "sess_live", turn_id: "turn_live", status, message,
    events_path: null, checkpoint_path: null,
    ...(status === "needs_approval"
      ? { approval: { approval_id: "apv_1", tool_name: "write_file", risk_level: "medium", message: "", expected_effect: "" } }
      : {}),
  },
}) as unknown as StreamEvent;

it("keeps the continuation when the replay of the waiting turn ends after it", async () => {
  const routes: Record<string, unknown> = {
    "GET /api/models": { profiles: [PROFILE], chat_profiles: [PROFILE] },
    "GET /api/sessions/sess_live": {
      session: { session_id: "sess_live", title: "Fix it", status: "open", created_at: "2026-12-04T10:00:00Z", updated_at: "2026-12-04T10:00:01Z", turn_count: 1 },
      turns: [{
        turn_id: "turn_live", session_id: "sess_live", turn_type: "prompt", status: "needs_approval",
        prompt_text: "write the report", created_at: "2026-12-04T10:00:00Z", completed_at: null, summary: null,
      }],
      parked_approvals: [{ approval_id: "apv_1", turn_id: "turn_live", tool_name: "write_file", created_at: "2026-12-04T10:00:00Z" }],
    },
    "GET /api/approvals/resumable": { session_id: "sess_live", turns: [] },
    "GET /api/approvals": [{
      approval_id: "apv_1", action_id: "act_1", tool_name: "write_file", capability: "file_write_execution",
      risk_level: "medium", status: "pending", target: "notes.md", session_id: "sess_live", turn_id: "turn_live",
      critical: false, is_expired: false, created_at: "2026-12-04T10:00:00Z",
    }],
  };
  stubFetch(routes);
  let replay: () => void = () => {};
  followMock.mockImplementation(async (_id: string, onEvent: (event: StreamEvent) => void) => {
    await new Promise<void>((resolve) => (replay = resolve));
    onEvent(answer("needs_approval", ""));
  });
  let finish: () => void = () => {};
  resumeMock.mockImplementation(async (_id: string, onEvent: (event: StreamEvent) => void) => {
    await new Promise<void>((resolve) => (finish = resolve));
    onEvent(answer("completed", "Nothing was written."));
  });
  vi.spyOn(api, "resolveApproval").mockImplementation(async () => {
    routes["GET /api/approvals"] = [];
    return {
      approval_id: "apv_1", status: "denied",
      resume: { resumable: true, session_id: "sess_live", turn_id: "turn_live" },
    } as unknown as Awaited<ReturnType<typeof api.resolveApproval>>;
  });

  render(BuildView, { props: { sessionId: "sess_live" } });
  await fireEvent.click(await screen.findByRole("button", { name: "No" }));
  await waitFor(() => expect(resumeMock).toHaveBeenCalledWith("apv_1", expect.any(Function)));
  finish();
  replay();
  expect(await screen.findByText("Nothing was written.")).toBeInTheDocument();
  await new Promise((done) => setTimeout(done, 20));
  expect(screen.getByText("Nothing was written.")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "No" })).toBeNull();
});
