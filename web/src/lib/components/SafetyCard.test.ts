import { fireEvent, render, screen, waitFor, within } from "@testing-library/svelte";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { api, ApiError, auth, setToken } from "../api";
import { contract } from "../generated/apiContract";
import type { ApprovalDetailView, ApprovalInfo } from "../apiTypes";
import { RESOLVED_HERE } from "../approvalResume";
import SafetyCard from "./SafetyCard.svelte";

beforeEach(() => setToken("test-token"));
afterEach(() => {
  setToken(null);
  vi.restoreAllMocks();
});

const INFO = {
  action_id: "act_1",
  approval_id: "ap_1",
  tool_name: "write_file",
  arguments: { path: "notes.md", text: "one\ntwo\n" },
  risk_level: "medium",
  reasons: [],
  message: "Raiker wants to write notes.md",
  expected_effect: "Writes one file in your workspace.",
  resumable: true,
  queue_position: 1,
  queue_total: 1,
  queued_calls: 0,
} as ApprovalInfo;

function detail(approval: Partial<ApprovalDetailView["approval"]> = {}, kind = "file_diff"): ApprovalDetailView {
  return {
    approval: {
      approval_id: "ap_1",
      status: "pending",
      capability: "file_write_execution",
      is_expired: false,
      critical: false,
      ...approval,
    },
    arguments: {},
    diff: null,
    diff_path: null,
    preview_kind: kind,
    metadata_only_notice: "",
    executes_on_approval: true,
    execution_evidence: {},
  } as unknown as ApprovalDetailView;
}

function stub(view: ApprovalDetailView, sideEffect = "reversible") {
  vi.spyOn(api, "approval").mockResolvedValue(view);
  vi.spyOn(api, "capabilityGate").mockResolvedValue({ side_effect: sideEffect } as never);
}

it("asks one question, shows its subject, and answers with a numbered list", async () => {
  stub({ ...detail(), arguments: { path: "notes.md", text: "one\ntwo\n" } } as ApprovalDetailView);
  render(SafetyCard, { props: { approval: INFO } });

  expect(await screen.findByText("Can be undone afterwards.")).toBeInTheDocument();
  expect(screen.getByText("Waiting for your decision")).toBeInTheDocument();
  const labels = Array.from(document.querySelectorAll("dt")).map((node) => node.textContent);
  expect(labels).toEqual([
    "What will happen",
    "Affects",
    "Data involved",
    "Safer alternative",
  ]);
  expect(screen.getByText("Allow Raiker to write this file?")).toBeInTheDocument();
  expect(screen.getByTestId("safety-subject")).toHaveTextContent("notes.md");
  expect(screen.getByTestId("safety-why")).toBeInTheDocument();
  // Numbered as drawn, and nothing starts out picked.
  const rows = within(screen.getByRole("group", { name: "Your decision" })).getAllByRole("button");
  expect(rows.map((row) => row.textContent?.replace(/\s+/g, " ").trim())).toEqual([
    "1 Yes, just this once", "2 No", "3 No, and tell Raiker what to do instead",
  ]);
  expect(document.querySelector(".choice.picked")).toBeNull();
  expect(screen.getByTestId("safety-affects")).toHaveTextContent("notes.md");
  expect(screen.getByTestId("safety-data")).toHaveTextContent("2 lines of text.");
  expect(screen.getByRole("button", { name: "No" })).toBeInTheDocument();
  // A file change is edited in place; nothing sends the owner to Approvals.
  expect(screen.getByRole("button", { name: /Edit first/ })).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: /Approvals/ })).toBeNull();
  expect(screen.getByRole("button", { name: "Yes, just this once" })).toBeInTheDocument();
  expect(document.body).not.toHaveTextContent(/always allow/i);
  expect(document.querySelector("[data-raiker-safety]")).not.toBeNull();
});

it("decides in place and announces it, so every other place clears", async () => {
  stub(detail());
  const resolve = vi.spyOn(api, "resolveApproval").mockResolvedValue({
    approval_id: "ap_1",
    status: "approved",
    resume: { resumable: true, session_id: "sess_1", turn_id: "turn_1" },
  } as never);
  const heard = vi.fn();
  window.addEventListener(RESOLVED_HERE, heard);
  const onDecided = vi.fn();
  render(SafetyCard, { props: { approval: INFO, sessionId: "sess_1", onDecided } });

  await fireEvent.click(await screen.findByRole("button", { name: "Yes, just this once" }));
  await waitFor(() => expect(onDecided).toHaveBeenCalledWith(true, true));
  expect(resolve).toHaveBeenCalledWith("ap_1", { approve: true, reason: "allowed once in the conversation" });
  expect(heard).toHaveBeenCalledTimes(1);
  window.removeEventListener(RESOLVED_HERE, heard);
});

it("marks an unanswered approval Not done, with Ask again and the time limit", async () => {
  stub(detail({ is_expired: true }));
  vi.spyOn(api, "settings").mockResolvedValue({
    settings: { "security.approval_timeout_minutes": 60 },
  } as never);
  const onAskAgain = vi.fn();
  render(SafetyCard, { props: { approval: INFO, onAskAgain } });

  expect(await screen.findByText("Not done: no decision")).toBeInTheDocument();
  expect(await screen.findByText(/Nobody answered within 1 hour/)).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Change the time limit" })).toHaveAttribute(
    "href",
    "#/settings?tab=security",
  );
  expect(screen.queryByRole("button", { name: "Yes, just this once" })).not.toBeInTheDocument();
  // Nothing to change any more, so no safer alternative pointing at Change.
  expect(screen.queryByTestId("safety-alternative")).not.toBeInTheDocument();
  await fireEvent.click(screen.getByRole("button", { name: "Ask again" }));
  expect(onAskAgain).toHaveBeenCalledTimes(1);
});

it("turns a decision the server refused as expired into the Not done state", async () => {
  stub(detail());
  vi.spyOn(api, "settings").mockResolvedValue({ settings: {} } as never);
  vi.spyOn(api, "resolveApproval").mockRejectedValue(
    new ApiError(409, "approval_expired", "approval_expired"),
  );
  render(SafetyCard, { props: { approval: INFO } });

  await fireEvent.click(await screen.findByRole("button", { name: "No" }));
  expect(await screen.findByText("Not done: no decision")).toBeInTheDocument();
  expect(await screen.findByText(/Nobody answered within 30 minutes/)).toBeInTheDocument();
});

it("decides a critical action in place, after the password", async () => {
  stub(detail({ critical: true }), "critical");
  const elevate = vi.spyOn(auth, "elevate").mockResolvedValue({ token: "elevated" } as never);
  const resolve = vi.spyOn(api, "resolveCriticalApproval").mockResolvedValue({ status: "approved", executes_action: true } as never);
  const onDecided = vi.fn();
  render(SafetyCard, { props: { approval: INFO, sessionId: "sess_1", onDecided } });

  expect(await screen.findByText(/Confirm it is you/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Yes, just this once" })).not.toBeInTheDocument();
  await fireEvent.click(screen.getByRole("button", { name: "Approve…" }));
  await fireEvent.input(screen.getByLabelText(/Why are you approving/), { target: { value: "needed for the release" } });
  await fireEvent.input(screen.getByLabelText("Password"), { target: { value: "pw" } });
  await fireEvent.click(screen.getByRole("button", { name: "Confirm and approve" }));
  await waitFor(() => expect(onDecided).toHaveBeenCalledWith(true, true));
  expect(elevate).toHaveBeenCalledWith("pw", undefined);
  expect(resolve).toHaveBeenCalledWith("ap_1", { approve: true, reason: "needed for the release" });
});

it("applies the owner's edited version of a file in place", async () => {
  stub({ ...detail(), arguments: { path: "notes.md", text: "one\ntwo\n" } } as ApprovalDetailView);
  const replace = vi.spyOn(api, "replaceApproval").mockResolvedValue({ replacement_approval_id: "ap_2" } as never);
  const resolve = vi.spyOn(api, "resolveApproval").mockResolvedValue({ approval_id: "ap_2", status: "approved" } as never);
  const onDecided = vi.fn();
  render(SafetyCard, { props: { approval: INFO, sessionId: "sess_1", onDecided } });
  await fireEvent.click(await screen.findByRole("button", { name: /Edit first/ }));
  const box = screen.getByLabelText(/Edit the change/);
  await fireEvent.input(box, { target: { value: "one\nTWO\n" } });
  await fireEvent.click(screen.getByRole("button", { name: "Apply my version" }));
  await waitFor(() => expect(onDecided).toHaveBeenCalledWith(true, true));
  expect(replace).toHaveBeenCalledWith("ap_1", expect.objectContaining({ text: "one\nTWO\n" }));
  expect(resolve).toHaveBeenCalledWith("ap_2", expect.objectContaining({ approve: true }));
});

it("holds an allowed connector write with a countdown and Undo, and says when it was taken back (QUI-F19)", async () => {
  stub(detail({ capability: "connector_write" }, "connector_request"), "external");
  let finish: (value: unknown) => void = () => {};
  vi.spyOn(api, "resolveApproval").mockReturnValue(new Promise((resolve) => (finish = resolve)) as never);
  const undo = vi.spyOn(contract, "undoHeldSend").mockResolvedValue({ ok: true, approval_id: "ap_1", status: "undone" });
  const connectorWrite = { ...INFO, tool_name: "connector_write", arguments: { connector_id: "gmail", operation_id: "send", account: "Personal Gmail" } } as ApprovalInfo;
  render(SafetyCard, { props: { approval: connectorWrite, sessionId: "sess_1" } });

  await fireEvent.click(await screen.findByRole("button", { name: "Yes, just this once" }));
  expect(await screen.findByText("Sending in 10 s")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Yes, just this once" })).not.toBeInTheDocument();
  await fireEvent.click(screen.getByRole("button", { name: "Undo" }));
  expect(undo).toHaveBeenCalledWith("ap_1");
  finish({ approval_id: "ap_1", status: "undone", resume: { resumable: true, session_id: "sess_1", turn_id: "turn_1" } });
  expect(await screen.findByText("Not sent: you took it back")).toBeInTheDocument();
});

it("does not hold anything that is not sent through a connection", async () => {
  stub(detail());
  vi.spyOn(api, "resolveApproval").mockResolvedValue({ approval_id: "ap_1", status: "approved", resume: { resumable: false } } as never);
  render(SafetyCard, { props: { approval: INFO } });
  await fireEvent.click(await screen.findByRole("button", { name: "Yes, just this once" }));
  expect(screen.queryByText(/Sending in/)).not.toBeInTheDocument();
});

// Allow for this task: allowed once, then the rule with its limits.
const DRAFT = {
  approval_id: "ap_1",
  tool_name: "write_file",
  risk_level: "medium",
  project_id: null,
  limits: { scope: "conversation", targets: [], max_uses: 10, expires_hours: 8, attachments: false, sensitive_asks: true },
};

it("allows this once and keeps a rule with the limits chosen (QUI-P05)", async () => {
  stub(detail());
  const resolve = vi.spyOn(api, "resolveApproval").mockResolvedValue({
    approval_id: "ap_1", status: "approved", resume: { resumable: true, session_id: "sess_1", turn_id: "turn_1" },
  } as never);
  vi.spyOn(contract, "limitRuleDraft").mockResolvedValue(DRAFT as never);
  const create = vi.spyOn(contract, "createLimitRule").mockResolvedValue({
    ok: true,
    grant: { limits_words: ["Only in the conversation it was allowed in", "10 of 10 uses left", "Attachments still ask"] },
  } as never);
  render(SafetyCard, { props: { approval: INFO, sessionId: "sess_1" } });

  await fireEvent.click(await screen.findByRole("button", { name: "Allow for this task…" }));
  await fireEvent.click(await screen.findByRole("button", { name: "Allow and keep these limits" }));
  await waitFor(() => expect(create).toHaveBeenCalled());
  // The decision first, then the rule: a refused rule never loses the decision.
  expect(resolve.mock.invocationCallOrder[0]).toBeLessThan(create.mock.invocationCallOrder[0]);
  expect(create).toHaveBeenCalledWith("ap_1", { limits: DRAFT.limits });
  expect(
    await screen.findByText("Allowed. Only in the conversation it was allowed in · 10 of 10 uses left · Attachments still ask."),
  ).toHaveAttribute("role", "status");
});

it("says it was allowed once only when the rule is refused (QUI-P05)", async () => {
  stub(detail());
  vi.spyOn(api, "resolveApproval").mockResolvedValue({ approval_id: "ap_1", status: "approved" } as never);
  vi.spyOn(contract, "limitRuleDraft").mockResolvedValue(DRAFT as never);
  vi.spyOn(contract, "createLimitRule").mockRejectedValue(new ApiError(422, "grant_limit_expiry_invalid", "refused"));
  render(SafetyCard, { props: { approval: INFO } });

  await fireEvent.click(await screen.findByRole("button", { name: "Allow for this task…" }));
  await fireEvent.click(await screen.findByRole("button", { name: "Allow and keep these limits" }));
  expect(await screen.findByText(/^Allowed once\. Choose an expiry from 1 hour to 1 week\./)).toBeInTheDocument();
});

it("shows the proposed change on the card itself (FIXED-1430)", async () => {
  const view = detail();
  view.diff = "--- a/notes.md\n+++ b/notes.md\n@@ -1 +1 @@\n-one\n+uno\n";
  view.diff_path = "notes.md";
  stub(view);
  render(SafetyCard, { props: { approval: INFO } });

  const diff = await screen.findByTestId("safety-diff");
  expect(diff).toHaveTextContent("notes.md");
  expect(diff.textContent).toContain("uno");
});

it("folds a long change so the decision stays in view", async () => {
  const view = detail();
  view.diff = "--- a/notes.md\n+++ b/notes.md\n@@ -1,20 +1,20 @@\n" + Array.from({ length: 20 }, (_, i) => `-l${i}\n+L${i}`).join("\n") + "\n";
  view.diff_path = "notes.md";
  stub(view);
  render(SafetyCard, { props: { approval: INFO } });
  const diff = await screen.findByTestId("safety-diff");
  expect(diff.textContent).not.toContain("L19");
});

it("draws no change block when the approval has no diff", async () => {
  stub(detail({}, "arguments"));
  render(SafetyCard, { props: { approval: INFO } });
  await screen.findByText("Waiting for your decision");
  expect(screen.queryByTestId("safety-diff")).toBeNull();
});

const MEMORY = {
  ...INFO,
  tool_name: "memory_write",
  arguments: { text: "My phone number is +1 415 555 0134." },
  reasons: ["memory_held_personal"],
  message: "Raiker wants to save a memory",
  expected_effect: "Stores this exact text as a memory.",
} as ApprovalInfo;

function memoryDetail(): ApprovalDetailView {
  return detail({ capability: "memory_write_execution" }, "none");
}

it("says why a held memory waits, and links to where that is changed", async () => {
  stub(memoryDetail());
  render(SafetyCard, { props: { approval: MEMORY } });
  expect(
    await screen.findByText(/Personal details, such as a phone number or address/),
  ).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Change this rule" })).toHaveAttribute("href", "#/memory");
});

it("saves an edited memory: approve, then the owner's wording is kept", async () => {
  stub(memoryDetail());
  const resolve = vi.spyOn(api, "resolveApproval").mockResolvedValue({
    approval_id: "ap_1", status: "executed", execution: { capability: "memory_write_execution", path: null, memory_id: "mem_9" },
  } as never);
  const edit = vi.spyOn(api, "editMemory").mockResolvedValue({ ok: true } as never);
  render(SafetyCard, { props: { approval: MEMORY } });
  await fireEvent.click(await screen.findByRole("button", { name: /Edit first/ }));
  const box = screen.getByLabelText("Edit what is saved");
  await fireEvent.input(box, { target: { value: "My work phone is +1 415 555 0199." } });
  await fireEvent.click(screen.getByRole("button", { name: "Save edited" }));
  await waitFor(() => expect(edit).toHaveBeenCalledWith("mem_9", "My work phone is +1 415 555 0199."));
  expect(resolve).toHaveBeenCalledWith("ap_1", expect.objectContaining({ approve: true }));
});

it("D declines a held memory while focus is in the card", async () => {
  stub(memoryDetail());
  const resolve = vi.spyOn(api, "resolveApproval").mockResolvedValue({
    approval_id: "ap_1", status: "approved",
  } as never);
  render(SafetyCard, { props: { approval: MEMORY } });
  const deny = await screen.findByRole("button", { name: "No" });
  await fireEvent.keyDown(deny, { key: "d" });
  await waitFor(() => expect(resolve).toHaveBeenCalledWith("ap_1", expect.objectContaining({ approve: false })));
});

// Moved here from the removed floating card: the one place a command
// is decided still offers this exact command for this conversation.
it("allows a plain command in this conversation, then approves it", async () => {
  stub(detail({ tool_name: "shell", capability: "shell_execution", target: "python3 -m unittest -q", session_id: "sess_1" }, "arguments"));
  const rule = vi.spyOn(contract, "createLimitRule").mockResolvedValue({ ok: true } as never);
  const resolve = vi.spyOn(api, "resolveApproval").mockResolvedValue({
    approval_id: "ap_1", status: "approved", resume: { resumable: true, session_id: "sess_1", turn_id: "t" },
  } as never);
  render(SafetyCard, { props: { approval: { ...INFO, tool_name: "shell" }, sessionId: "sess_1" } });
  await fireEvent.click(await screen.findByRole("button", { name: /don't ask again in this conversation for python3 -m unittest -q/ }));
  await waitFor(() => expect(rule).toHaveBeenCalledWith("ap_1", {
    limits: { scope: "conversation", max_uses: 100, expires_hours: 8 }, this_command: true,
  }));
  expect(resolve).toHaveBeenCalled();
});

it("offers only the exact command when the turn asks whatever the rules", async () => {
  stub(detail({ tool_name: "shell", capability: "shell_execution", target: "npm test", session_id: "sess_1" }, "arguments"));
  vi.spyOn(contract, "alwaysAllowOffer").mockResolvedValue({ approval_id: "ap_1", kind: "command", subject: "npm test", rules_apply: false });
  render(SafetyCard, { props: { approval: { ...INFO, tool_name: "shell" }, sessionId: "sess_1" } });
  expect(await screen.findByRole("button", { name: /don't ask again in this conversation for npm test/ })).toBeInTheDocument();
  await waitFor(() => expect(screen.queryByRole("button", { name: "Allow for this task…" })).toBeNull());
  expect(screen.queryByRole("button", { name: /don't ask again for/ })).toBeNull();
});

it("offers a rule for the task only once the server says rules apply", async () => {
  stub(detail({ tool_name: "shell", capability: "shell_execution", target: "npm test", session_id: "sess_1" }, "arguments"));
  let answer!: (offer: Awaited<ReturnType<typeof contract.alwaysAllowOffer>>) => void;
  vi.spyOn(contract, "alwaysAllowOffer").mockReturnValue(new Promise((done) => { answer = done; }));
  render(SafetyCard, { props: { approval: { ...INFO, tool_name: "shell" }, sessionId: "sess_1" } });
  await screen.findByRole("button", { name: /don't ask again in this conversation for npm test/ });
  expect(screen.queryByRole("button", { name: "Allow for this task…" })).toBeNull();
  answer({ approval_id: "ap_1", kind: "command", subject: "npm test", rules_apply: true });
  expect(await screen.findByRole("button", { name: "Allow for this task…" })).toBeInTheDocument();
});

it("offers no conversation grant for a command a shell would reinterpret", async () => {
  stub(detail({ tool_name: "shell", capability: "shell_execution", target: "rm -rf build && ls", session_id: "sess_1" }, "arguments"));
  render(SafetyCard, { props: { approval: { ...INFO, tool_name: "shell" }, sessionId: "sess_1" } });
  expect(await screen.findByRole("button", { name: "Yes, just this once" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /don't ask again in this conversation/ })).toBeNull();
});

it("offers don't ask again only for what the server offers, and keeps the rule before the turn continues", async () => {
  stub(detail({ capability: "shell_execution" }, "command"));
  vi.spyOn(contract, "alwaysAllowOffer").mockResolvedValue({ approval_id: "ap_1", kind: "command", subject: "npm test", rules_apply: true });
  const order: string[] = [];
  vi.spyOn(api, "resolveApproval").mockImplementation(async () => { order.push("decided"); return { approval_id: "ap_1", status: "approved" } as never; });
  vi.spyOn(contract, "createAlwaysAllow").mockImplementation(async () => { order.push("rule"); return {} as never; });
  const info = { ...INFO, tool_name: "run_command", arguments: { command: "npm test -- --run" } } as ApprovalInfo;
  render(SafetyCard, { props: { approval: info, onDecided: () => { order.push("continues"); } } });
  expect(screen.getByText("Allow Raiker to run this command?")).toBeInTheDocument();
  expect(screen.getByTestId("safety-subject")).toHaveTextContent("npm test -- --run");
  await fireEvent.click(await screen.findByRole("button", { name: /^Yes, and don't ask again for npm test …/ }));
  await waitFor(() => expect(order).toEqual(["decided", "rule", "continues"]));
  expect(await screen.findByText(/“npm test …” now runs without asking/)).toBeInTheDocument();
});

it("offers no standing yes when the server offers none", async () => {
  stub(detail());
  vi.spyOn(contract, "alwaysAllowOffer").mockResolvedValue({ approval_id: "ap_1", kind: null, subject: null, rules_apply: true });
  render(SafetyCard, { props: { approval: INFO } });
  await screen.findByRole("button", { name: "Yes, just this once" });
  await waitFor(() => expect(contract.alwaysAllowOffer).toHaveBeenCalled());
  expect(screen.queryByRole("button", { name: /don't ask again/ })).toBeNull();
});

it("declines with what to do instead, in the owner's words", async () => {
  stub(detail());
  const resolve = vi.spyOn(api, "resolveApproval").mockResolvedValue({ approval_id: "ap_1", status: "denied", resume: { resumable: true } } as never);
  const onDecided = vi.fn();
  render(SafetyCard, { props: { approval: INFO, onDecided } });
  await fireEvent.click(await screen.findByRole("button", { name: "No, and tell Raiker what to do instead" }));
  const box = screen.getByLabelText("What should Raiker do instead?");
  expect(screen.getByRole("button", { name: "Decline and send" })).toBeDisabled();
  // Escape goes back with nothing decided.
  await fireEvent.keyDown(box, { key: "Escape" });
  expect(resolve).not.toHaveBeenCalled();
  await fireEvent.click(screen.getByRole("button", { name: "No, and tell Raiker what to do instead" }));
  const again = screen.getByLabelText("What should Raiker do instead?");
  await fireEvent.input(again, { target: { value: "  Put it in ideas.md  " } });
  await fireEvent.keyDown(again, { key: "Enter" });
  await waitFor(() => expect(onDecided).toHaveBeenCalledWith(false, true));
  expect(resolve).toHaveBeenCalledWith("ap_1", { approve: false, reason: "declined in the conversation", feedback: "Put it in ideas.md" });
});

it.each([["1", true], ["2", false], ["Escape", false], ["a", true]])("%s decides while focus is in the list", async (key, approve) => {
  stub(detail());
  const resolve = vi.spyOn(api, "resolveApproval").mockResolvedValue({ approval_id: "ap_1", status: "approved" } as never);
  render(SafetyCard, { props: { approval: INFO } });
  const row = await screen.findByRole("button", { name: "No" });
  await fireEvent.keyDown(document.body, { key });
  expect(resolve).not.toHaveBeenCalled();
  await fireEvent.keyDown(row, { key });
  await waitFor(() => expect(resolve).toHaveBeenCalledWith("ap_1", expect.objectContaining({ approve })));
  expect(resolve).toHaveBeenCalledTimes(1);
});

it("keeps the answer and its rule when the allowed command ran and failed", async () => {
  stub(detail({ tool_name: "shell", capability: "shell_execution", target: "npm test", session_id: "sess_1" }, "arguments"));
  const rule = vi.spyOn(contract, "createLimitRule").mockResolvedValue({ ok: true } as never);
  vi.spyOn(api, "resolveApproval").mockRejectedValue(
    new ApiError(409, "target_not_executed:exit_code:1", "", { resumable: true, sessionId: "sess_1", turnId: "t", queuedCalls: 0 }),
  );
  const onDecided = vi.fn();
  render(SafetyCard, { props: { approval: { ...INFO, tool_name: "shell" }, sessionId: "sess_1", onDecided } });
  await fireEvent.click(await screen.findByRole("button", { name: /don't ask again in this conversation for npm test/ }));
  await waitFor(() => expect(onDecided).toHaveBeenCalledWith(true, true));
  expect(rule).toHaveBeenCalled();
  expect(screen.queryByText(/Nothing ran/)).toBeNull();
});

it("says nothing ran only when the action was stopped before it ran", async () => {
  stub(detail());
  vi.spyOn(api, "resolveApproval").mockRejectedValue(new ApiError(409, "target_not_executed:gate_closed", ""));
  const onDecided = vi.fn();
  render(SafetyCard, { props: { approval: INFO, onDecided } });
  await fireEvent.click(await screen.findByRole("button", { name: "Yes, just this once" }));
  expect(await screen.findByText(/Nothing ran/)).toBeInTheDocument();
  expect(onDecided).not.toHaveBeenCalled();
});

it("says in the open that a background command keeps running", async () => {
  stub({ ...detail(), arguments: { command: "npm run dev", background: true } } as ApprovalDetailView);
  render(SafetyCard, { props: { approval: INFO } });
  expect(await screen.findByTestId("safety-background")).toHaveTextContent("until it ends or you stop it");
});
