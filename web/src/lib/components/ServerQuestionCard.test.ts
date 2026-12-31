import { fireEvent, render, screen, waitFor } from "@testing-library/svelte";
import { afterEach, describe, expect, it, vi } from "vitest";
import { stubFetch } from "../test-helpers";
import ServerQuestionCard from "./ServerQuestionCard.svelte";

const QUESTION = {
  question_id: "elicit_1",
  session_id: "sess_1",
  server: "Travel desk",
  message: "Where are you going?",
  expires_in_s: 290,
  fields: [
    { name: "city", kind: "string", label: "City", description: "", required: true, default: null, options: [],
      format: null, minimum: null, maximum: null, min_length: null, max_length: null },
    { name: "nights", kind: "integer", label: "Nights", description: "", required: true, default: 2, options: [],
      format: null, minimum: 1, maximum: 14, min_length: null, max_length: null },
    { name: "room", kind: "enum", label: "Room", description: "", required: false, default: null,
      options: [{ value: "single", label: "Single" }, { value: "double", label: "Double" }],
      format: null, minimum: null, maximum: null, min_length: null, max_length: null },
  ],
};

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("ServerQuestionCard", () => {
  it("names the server, says where the answers go, and sends them", async () => {
    const fetchMock = stubFetch({
      "GET /api/sessions/sess_1/elicitations": { questions: [QUESTION] },
      "POST /api/elicitations/elicit_1": { question_id: "elicit_1", action: "accept" },
    });
    render(ServerQuestionCard, { props: { sessionId: "sess_1", active: true } });

    expect(await screen.findByRole("region", { name: "Travel desk asks" })).toBeInTheDocument();
    expect(screen.getByText(/Your answers go to Travel desk only/)).toBeInTheDocument();
    await fireEvent.input(screen.getByLabelText(/City/), { target: { value: "Kyoto" } });
    await fireEvent.click(screen.getByRole("button", { name: "Send answer" }));

    await waitFor(() => {
      const sent = fetchMock.mock.calls.find(([url]) => String(url).includes("/api/elicitations/elicit_1"));
      expect(sent).toBeDefined();
      expect(JSON.parse(String((sent?.[1] as RequestInit).body))).toEqual({
        action: "accept",
        content: { city: "Kyoto", nights: 2 },
      });
    });
    await waitFor(() => expect(screen.queryByRole("region", { name: "Travel desk asks" })).toBeNull());
  });

  it("declines without sending any answers", async () => {
    const fetchMock = stubFetch({
      "GET /api/sessions/sess_1/elicitations": { questions: [QUESTION] },
      "POST /api/elicitations/elicit_1": { question_id: "elicit_1", action: "decline" },
    });
    render(ServerQuestionCard, { props: { sessionId: "sess_1", active: true } });
    await fireEvent.click(await screen.findByRole("button", { name: "Don't answer" }));
    await waitFor(() => {
      const sent = fetchMock.mock.calls.find(([url]) => String(url).includes("/api/elicitations/elicit_1"));
      expect(JSON.parse(String((sent?.[1] as RequestInit).body))).toEqual({ action: "decline" });
    });
  });

  it("asks nothing while no turn is running", async () => {
    const fetchMock = stubFetch({ "GET /api/sessions/sess_1/elicitations": { questions: [QUESTION] } });
    render(ServerQuestionCard, { props: { sessionId: "sess_1", active: false } });
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(fetchMock).not.toHaveBeenCalled();
    expect(screen.queryByRole("region")).toBeNull();
  });

  it("says how long the server waits", async () => {
    stubFetch({ "GET /api/sessions/sess_1/elicitations": { questions: [QUESTION] } });
    render(ServerQuestionCard, { props: { sessionId: "sess_1", active: true } });
    expect(await screen.findByText(/waits about 5 min for an answer/)).toBeInTheDocument();
  });

  it("never reports an answer as sent when the server stopped waiting first", async () => {
    stubFetch({
      "GET /api/sessions/sess_1/elicitations": { questions: [QUESTION] },
      "POST /api/elicitations/elicit_1": { __status: 404, detail: { reason_code: "elicitation_not_found" } },
    });
    render(ServerQuestionCard, { props: { sessionId: "sess_1", active: true } });
    await fireEvent.input(await screen.findByLabelText(/City/), { target: { value: "Kyoto" } });
    await fireEvent.click(screen.getByRole("button", { name: "Send answer" }));
    expect(await screen.findByText(/stopped waiting before your answer arrived, so it was not sent/)).toBeInTheDocument();
  });

  it("shows a URL question's full address and opens it only on the owner's click", async () => {
    const fetchMock = stubFetch({
      "GET /api/sessions/sess_1/elicitations": {
        questions: [{ ...QUESTION, fields: [], mode: "url", url: "https://auth.example.com/connect?state=x", message: "Sign in" }],
      },
      "POST /api/elicitations/elicit_1": { question_id: "elicit_1", action: "accept" },
    });
    const open = vi.fn();
    vi.stubGlobal("open", open);
    render(ServerQuestionCard, { props: { sessionId: "sess_1", active: true } });

    expect(await screen.findByText("auth.example.com")).toBeInTheDocument();
    expect(screen.getByText("https://auth.example.com/connect?state=x")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Send answer" })).not.toBeInTheDocument();
    expect(open).not.toHaveBeenCalled();
    await fireEvent.click(screen.getByRole("button", { name: "Yes, open the page" }));
    expect(open).toHaveBeenCalledWith("https://auth.example.com/connect?state=x", "_blank", "noopener,noreferrer");
    await waitFor(() => {
      const post = fetchMock.mock.calls.find(([url, init]) => String(url).includes("/api/elicitations/elicit_1") && init?.method === "POST");
      expect(post).toBeTruthy();
      expect(JSON.parse(String(post![1]!.body)).action).toBe("accept");
    });
  });
});
