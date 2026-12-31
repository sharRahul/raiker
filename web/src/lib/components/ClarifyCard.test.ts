import { fireEvent, render, screen, waitFor } from "@testing-library/svelte";
import { afterEach, describe, expect, it, vi } from "vitest";

import ClarifyCard from "./ClarifyCard.svelte";
import { clarifyBody, clarifyText, ownerQuestions } from "../clarify";
import { stubFetch } from "../test-helpers";

afterEach(() => vi.unstubAllGlobals());

const option = (label: string) => ({ label, description: "" });
const ACCOUNT = { question: "Which account?", header: "Account", options: [option("Work Gmail"), option("Personal Gmail")], multiSelect: false };
const DAYS = { question: "Which days?", header: "Days", options: [option("Mon"), option("Tue"), option("Wed")], multiSelect: true };

function answered() {
  return { approval_id: "apr_1", status: "answered", answered: 2, resume: { resumable: true, session_id: "s1", turn_id: "t1" } };
}

describe("QUI-F02 clarifying questions as cards", () => {
  const sentBody = (fetchMock: ReturnType<typeof stubFetch>) =>
    JSON.parse(String((fetchMock.mock.calls.find(([url]) => String(url).includes("/answer"))?.[1] as RequestInit).body));

  it("sends a lone question the moment one option is picked", async () => {
    const fetchMock = stubFetch({ "POST /api/approvals/apr_1/answer": answered() });
    const onAnswered = vi.fn();
    render(ClarifyCard, { approvalId: "apr_1", questions: [ACCOUNT], onAnswered });
    expect(screen.getByText("Waiting for your answer")).toBeInTheDocument();
    const second = screen.getByRole("button", { name: "Personal Gmail" });
    await fireEvent.keyDown(second, { key: "2" });
    await waitFor(() => expect(onAnswered).toHaveBeenCalledWith(true, expect.anything()));
    expect(sentBody(fetchMock)).toEqual({ answers: { "Which account?": "Personal Gmail" } });
    expect(screen.getByText("Answered")).toBeInTheDocument();
  });

  it("steps through several questions, goes back, and reviews before sending", async () => {
    const fetchMock = stubFetch({ "POST /api/approvals/apr_1/answer": answered() });
    const onAnswered = vi.fn();
    render(ClarifyCard, { approvalId: "apr_1", questions: [ACCOUNT, DAYS], onAnswered });
    expect(screen.getByText("1 of 2")).toBeInTheDocument();
    await fireEvent.click(screen.getByRole("button", { name: "Work Gmail" }));
    expect(screen.getByText("2 of 2")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Next" })).toBeDisabled();
    await fireEvent.click(screen.getByRole("checkbox", { name: "Mon" }));
    await fireEvent.click(screen.getByRole("checkbox", { name: "Wed" }));
    await fireEvent.click(screen.getByRole("button", { name: "Next" }));
    expect(screen.getByText("Send these answers?")).toBeInTheDocument();
    expect(fetchMock.mock.calls.some(([url]) => String(url).includes("/answer"))).toBe(false);
    // Back to the first by its tab, with its answer still picked; change it.
    await fireEvent.click(screen.getByRole("button", { name: /^Account/ }));
    expect(screen.getByRole("button", { name: "Work Gmail" })).toHaveAttribute("aria-pressed", "true");
    await fireEvent.click(screen.getByRole("button", { name: "Personal Gmail" }));
    await fireEvent.click(screen.getByRole("button", { name: "Send answers" }));
    await waitFor(() => expect(onAnswered).toHaveBeenCalled());
    expect(sentBody(fetchMock)).toEqual({ answers: { "Which account?": "Personal Gmail", "Which days?": ["Mon", "Wed"] } });
    // Never the approval card's words.
    expect(screen.queryByRole("button", { name: /just this once|^No/ })).not.toBeInTheDocument();
  });

  it("takes something else in the owner's own words", async () => {
    const fetchMock = stubFetch({ "POST /api/approvals/apr_1/answer": answered() });
    render(ClarifyCard, { approvalId: "apr_1", questions: [ACCOUNT] });
    const own = screen.getByLabelText("Something else, in your own words");
    await fireEvent.input(own, { target: { value: "Neither, use Outlook" } });
    await fireEvent.keyDown(own, { key: "Enter" });
    await waitFor(() => expect(sentBody(fetchMock)).toEqual({ response: "Which account? — Neither, use Outlook" }));
  });

  it("shows a preview before an answer is sent", async () => {
    const fetchMock = stubFetch({ "POST /api/approvals/apr_1/answer": answered() });
    const LAYOUT = { ...ACCOUNT, options: [{ label: "Wide", description: "", preview: "[====]" }, option("Narrow")] };
    render(ClarifyCard, { approvalId: "apr_1", questions: [LAYOUT] });
    await fireEvent.click(screen.getByRole("button", { name: "Wide" }));
    expect(screen.getByTestId("clarify-preview")).toHaveTextContent("[====]");
    expect(fetchMock.mock.calls.some(([url]) => String(url).includes("/answer"))).toBe(false);
    await fireEvent.click(screen.getByRole("button", { name: "Send answer" }));
    await waitFor(() => expect(sentBody(fetchMock)).toEqual({ answers: { "Which account?": "Wide" } }));
  });

  it("sends the owner's own words when anything was typed or skipped", () => {
    const replies = [
      { picked: [], typed: "", skipped: true },
      { picked: ["Tue"], typed: "and Friday", skipped: false },
    ];
    expect(clarifyText([ACCOUNT, DAYS], replies)).toBe("Which account? — Skipped\nWhich days? — Tue, and Friday");
    expect(clarifyBody([ACCOUNT, DAYS], replies)).toEqual({ response: "Which account? — Skipped\nWhich days? — Tue, and Friday" });
    expect(clarifyBody([ACCOUNT], [{ picked: [], typed: "", skipped: true }])).toEqual({ response: "Which account? — Skipped" });
  });

  it("reads its questions from the approval when the surface does not hold them", async () => {
    stubFetch({
      "GET /api/approvals/apr_2": { approval: { tool_name: "ask_owner_question", status: "pending" }, arguments: { questions: [ACCOUNT] } },
    });
    render(ClarifyCard, { approvalId: "apr_2" });
    expect(await screen.findByText("Which account?")).toBeInTheDocument();
  });

  it("only treats the question tool as a question", () => {
    expect(ownerQuestions({ tool_name: "write_file", arguments: { questions: [ACCOUNT] } })).toBeNull();
    expect(ownerQuestions({ tool_name: "ask_owner_question", arguments: { questions: [ACCOUNT] } })?.[0].options[1].label).toBe("Personal Gmail");
  });
});
