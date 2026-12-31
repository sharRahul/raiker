// A page that reloads while an answer is being written rejoins that answer
// (GET /api/sessions/{id}/live-turn) instead of showing a half-finished turn.
import { fireEvent, render, screen, waitFor } from "@testing-library/svelte";
import { afterEach, describe, expect, it, vi } from "vitest";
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
import ChatView from "./ChatView.svelte";

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  followMock.mockReset();
  resumeMock.mockReset();
  resetModels();
});

const DEFAULT_READY_PROFILE = {
  profile_id: "test-ready", provider: "ollama", model: "test-model",
  selected: true, configured: true, ready: true, readiness_state: "ready",
};

const SESSION = {
  "GET /api/models": {
    profiles: [DEFAULT_READY_PROFILE],
    chat_profiles: [DEFAULT_READY_PROFILE],
    current_profile_id: null,
    current_model: null,
    advisor_profile_id: null,
    advisor_model_gate_state: "enabled_runtime",
    hosted_model_gate_state: "enabled_runtime",
    private_network_model_gate_state: "enabled_runtime",
    remote_profile_count: 0,
    fallback_sequence: [],
    no_silent_hosted_fallback: true,
  },
  "GET /api/sessions/sess_live": {
    session: {
      session_id: "sess_live",
      title: "Running",
      status: "open",
      created_at: "2026-12-04T10:00:00Z",
      updated_at: "2026-12-04T10:00:01Z",
      turn_count: 1,
    },
    turns: [
      {
        turn_id: "turn_live",
        session_id: "sess_live",
        turn_type: "prompt",
        status: "open",
        prompt_text: "write the report",
        created_at: "2026-12-04T10:00:00Z",
        completed_at: null,
        summary: null,
      },
    ],
  },
};

const delta = (text: string): StreamEvent => ({
  kind: "text_delta",
  text,
  event_type: "",
  payload: {},
  response: null,
  session_id: "sess_live",
  turn_id: "turn_live",
} as StreamEvent);

describe("ChatView rejoining a running turn", () => {
  it("replays the running answer into its own turn and follows it to the end", async () => {
    stubFetch(SESSION);
    let finish: () => void = () => {};
    followMock.mockImplementation(async (_id: string, onEvent: (event: StreamEvent) => void) => {
      onEvent(delta("Half "));
      onEvent(delta("written"));
      await new Promise<void>((resolve) => (finish = resolve));
      onEvent({
        kind: "final",
        text: "",
        event_type: "",
        payload: {},
        session_id: "sess_live",
        turn_id: "turn_live",
        response: {
          request_id: "r",
          session_id: "sess_live",
          turn_id: "turn_live",
          status: "completed",
          message: "Half written, now done.",
          events_path: null,
          checkpoint_path: null,
        },
      } as StreamEvent);
    });

    render(ChatView, { props: { sessionId: "sess_live" } });
    await waitFor(() => expect(screen.getByText(/Half written/)).toBeInTheDocument());
    expect(followMock).toHaveBeenCalledWith("sess_live", expect.any(Function), expect.any(AbortSignal), 0, undefined);
    expect(screen.getAllByText("write the report")).toHaveLength(1);

    finish();
    await waitFor(() => expect(screen.getByText("Half written, now done.")).toBeInTheDocument());
  });

  it("keeps the continuation when the replay of the waiting turn ends after it", async () => {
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
    const live = SESSION["GET /api/sessions/sess_live"];
    stubFetch({
      ...SESSION,
      "GET /api/sessions/sess_live": {
        ...live,
        turns: [{ ...live.turns[0], status: "needs_approval" }],
        parked_approvals: [{ approval_id: "apv_1", turn_id: "turn_live", tool_name: "write_file", created_at: "2026-12-04T10:00:00Z" }],
      },
      "GET /api/approvals/resumable": { session_id: "sess_live", turns: [] },
    });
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
    vi.spyOn(api, "resolveApproval").mockResolvedValue({
      approval_id: "apv_1", status: "denied",
      resume: { resumable: true, session_id: "sess_live", turn_id: "turn_live" },
    } as unknown as Awaited<ReturnType<typeof api.resolveApproval>>);

    render(ChatView, { props: { sessionId: "sess_live" } });
    await fireEvent.click(await screen.findByRole("button", { name: "No" }));
    await waitFor(() => expect(resumeMock).toHaveBeenCalledWith("apv_1", expect.any(Function)));
    finish();
    replay();
    expect(await screen.findByText("Nothing was written.")).toBeInTheDocument();
    await new Promise((done) => setTimeout(done, 20));
    expect(screen.getByText("Nothing was written.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "No" })).toBeNull();
  });

  it("says how much activity a truncated replay missed, and still shows the answer", async () => {
    stubFetch(SESSION);
    followMock.mockImplementation(async (_id: string, onEvent: (event: StreamEvent) => void) => {
      onEvent(delta("Part"));
      onEvent({
        kind: "lifecycle", text: "", event_type: "replay_gap",
        payload: { dropped_events: 1200, max_events: 20000, final: true },
        response: null, session_id: "sess_live", turn_id: "turn_live",
      } as StreamEvent);
      onEvent({
        kind: "final", text: "", event_type: "", payload: {},
        session_id: "sess_live", turn_id: "turn_live",
        response: {
          request_id: "r", session_id: "sess_live", turn_id: "turn_live", status: "completed",
          message: "Report finished.", events_path: null, checkpoint_path: null,
        },
      } as StreamEvent);
    });
    render(ChatView, { props: { sessionId: "sess_live" } });
    const note = await screen.findByTestId("replay-gap-note");
    expect(note).toHaveTextContent(/missed 1,200 steps of activity/);
    expect(await screen.findByText("Report finished.")).toBeInTheDocument();
  });

  it("leaves the saved history alone when nothing is running", async () => {
    stubFetch(SESSION);
    followMock.mockRejectedValue(new Error("404"));
    render(ChatView, { props: { sessionId: "sess_live" } });
    await waitFor(() => expect(screen.getByText("write the report")).toBeInTheDocument());
    await waitFor(() => expect(followMock).toHaveBeenCalled());
    expect(screen.getAllByText("write the report")).toHaveLength(1);
  });

  const settledSession = {
    ...SESSION,
    "GET /api/sessions/sess_live": {
      ...SESSION["GET /api/sessions/sess_live"],
      turns: [
        {
          ...SESSION["GET /api/sessions/sess_live"].turns[0],
          status: "closed",
          completed_at: "2026-12-04T10:00:05Z",
          summary: "All done.",
        },
      ],
    },
  };
  const finalEvent = (message: string): StreamEvent => ({
    kind: "final", text: "", event_type: "", payload: {},
    session_id: "sess_live", turn_id: "turn_live",
    response: {
      request_id: "r", session_id: "sess_live", turn_id: "turn_live", status: "completed",
      message, events_path: null, checkpoint_path: null,
    },
  } as StreamEvent);

  it("pins a running snapshot to its turn and refreshes once if the host restarted before rejoin", async () => {
    const path = "GET /api/sessions/sess_live";
    const routes: Record<string, unknown> = {
      ...SESSION,
      [path]: { ...SESSION[path], turns: [{ ...SESSION[path].turns[0], status: "running" }] },
    };
    const fetchMock = stubFetch(routes);
    followMock.mockImplementation(async () => {
      routes[path] = settledSession[path];
      throw new Error("The old host no longer has the replay");
    });
    render(ChatView, { props: { sessionId: "sess_live" } });
    expect(await screen.findByText("All done.")).toBeInTheDocument();
    expect(screen.getAllByText("All done.")).toHaveLength(1);
    expect(followMock).toHaveBeenCalledExactlyOnceWith("sess_live", expect.any(Function), expect.any(AbortSignal), 0, "turn_live");
    expect(fetchMock.mock.calls.filter(([url]) => url === "/api/sessions/sess_live")).toHaveLength(2);
  });

  it("merges a turn that settled during the reload exactly once", async () => {
    stubFetch(settledSession);
    followMock.mockImplementation(async (_id: string, onEvent: (event: StreamEvent) => void) => {
      onEvent(delta("All "));
      onEvent(finalEvent("All done."));
    });
    render(ChatView, { props: { sessionId: "sess_live" } });
    await waitFor(() => expect(followMock).toHaveBeenCalled());
    await waitFor(() => expect(screen.getAllByText("All done.")).toHaveLength(1));
    expect(screen.getAllByText("write the report")).toHaveLength(1);
  });

  it("keeps a settled answer on screen when the rejoin breaks mid-replay", async () => {
    stubFetch(settledSession);
    followMock.mockImplementation(async (_id: string, onEvent: (event: StreamEvent) => void) => {
      onEvent(delta("All "));
      throw new Error("network dropped");
    });
    render(ChatView, { props: { sessionId: "sess_live" } });
    await waitFor(() => expect(followMock).toHaveBeenCalled());
    await waitFor(() => expect(screen.getByText("All done.")).toBeInTheDocument());
  });

  it("reads the saved record again when the stream ends without its answer", async () => {
    const fetchMock = stubFetch(SESSION);
    followMock.mockImplementation(async (_id: string, onEvent: (event: StreamEvent) => void) => {
      onEvent(delta("Half "));
      throw new Error("Replay ended before its final event");
    });
    render(ChatView, { props: { sessionId: "sess_live" } });
    await waitFor(() => expect(followMock).toHaveBeenCalledTimes(1));
    await waitFor(() => {
      const reads = fetchMock.mock.calls.filter((call: unknown[]) => String(call[0]).endsWith("/api/sessions/sess_live"));
      expect(reads.length).toBeGreaterThanOrEqual(2);
    });
    // The refresh does not rejoin again, so a settled turn cannot loop.
    expect(followMock).toHaveBeenCalledTimes(1);
  });
});
