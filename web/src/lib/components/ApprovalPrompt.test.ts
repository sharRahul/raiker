import { fireEvent, render, screen, waitFor } from "@testing-library/svelte";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { contract } from "../generated/apiContract";
import { api, setToken } from "../api";
import type { ApprovalView } from "../apiTypes";
import { uiPrefs } from "../prefs.svelte";
import ApprovalPrompt from "./ApprovalPrompt.svelte";

beforeEach(() => {
  setToken("test-token");
  window.location.hash = "#/new-chat";
});
afterEach(() => {
  setToken(null);
  uiPrefs.desktop = false;
  Object.defineProperty(document, "hidden", { value: false, configurable: true });
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

function approval(partial: Partial<ApprovalView> = {}): ApprovalView {
  return {
    approval_id: "ap_1",
    action_id: "act_1",
    status: "pending",
    tool_name: "write_file",
    capability: "file_write",
    risk_level: "medium",
    session_id: "sess_1",
    turn_id: "turn_1",
    created_at: "2026-09-03T00:00:00Z",
    age_seconds: 4,
    requires_approval: true,
    expires_at: null,
    is_expired: false,
    target: "",
    source_title: "",
    proposed_by: {
      principal_id: "prin_agent",
      principal_type: "ai_agent",
      display_name: "Raiker",
      subject: null,
      turn_id: "turn_1",
      key_id: null,
      issued_at: null,
      expires_at: null,
      state: "active",
    },
    approved_by: null,
    machine_identity: null,
    executes_action: false,
    critical: false,
    resolved_by: null,
    queue_position: 1,
    queue_total: 1,
    ...partial,
  };
}

it("announces a pending decision on whatever page is open and resolves it there", async () => {
  vi.spyOn(api, "approvals").mockResolvedValue([approval()]);
  const resolve = vi.spyOn(api, "resolveApproval").mockResolvedValue({
    ok: true,
    approval_id: "ap_1",
    status: "approved",
    executes_action: false,
  } as never);
  render(ApprovalPrompt);

  expect(await screen.findByText("Approval needed")).toBeInTheDocument();
  expect(screen.getByText("Write file")).toBeInTheDocument();

  await fireEvent.click(screen.getByRole("button", { name: /Approve once/ }));
  await waitFor(() =>
    expect(resolve).toHaveBeenCalledWith("ap_1", {
      approve: true,
      reason: "approved from the prompt",
    }),
  );
});

it("sends a critical decision to the inbox instead of answering it here", async () => {
  vi.spyOn(api, "approvals").mockResolvedValue([approval({ critical: true })]);
  render(ApprovalPrompt);

  expect(await screen.findByText(/needs your password/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /Approve once/ })).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Review" })).toBeInTheDocument();
});

it("keeps quiet on the Approvals page, which already lists everything", async () => {
  window.location.hash = "#/approvals";
  vi.spyOn(api, "approvals").mockResolvedValue([approval()]);
  render(ApprovalPrompt);

  await new Promise((resolve) => setTimeout(resolve, 20));
  expect(screen.queryByText("Approval needed")).not.toBeInTheDocument();
});

it("puts one decision aside without resolving it", async () => {
  vi.spyOn(api, "approvals").mockResolvedValue([
    approval(),
    approval({ approval_id: "ap_2", tool_name: "run_command" }),
  ]);
  const resolve = vi.spyOn(api, "resolveApproval");
  render(ApprovalPrompt);

  expect(await screen.findByText("1 of 2")).toBeInTheDocument();
  await fireEvent.click(screen.getByRole("button", { name: "Decide later" }));

  expect(await screen.findByText("Run command")).toBeInTheDocument();
  expect(resolve).not.toHaveBeenCalled();
});

// BUG-255 — a decision raised while Raiker is in the background.

/** Put a Notification constructor in place and report what it was handed. */
function stubNotifications(permission: NotificationPermission) {
  const raised: { title: string; options?: NotificationOptions }[] = [];
  class StubNotification {
    onclick: (() => void) | null = null;
    static permission = permission;
    constructor(title: string, options?: NotificationOptions) {
      raised.push({ title, options });
    }
    close() {}
  }
  vi.stubGlobal("Notification", StubNotification);
  return raised;
}

function setHidden(hidden: boolean) {
  Object.defineProperty(document, "hidden", { value: hidden, configurable: true });
  document.dispatchEvent(new Event("visibilitychange"));
}

it("announces a decision to the desktop when Raiker is not the window on screen", async () => {
  uiPrefs.desktop = true;
  const raised = stubNotifications("granted");
  setHidden(true);
  vi.spyOn(api, "approvals").mockResolvedValue([approval()]);

  render(ApprovalPrompt);

  await waitFor(() => expect(raised).toHaveLength(1));
  expect(raised[0].title).toBe("Raiker needs a decision");
  expect(raised[0].options?.body).toContain("Write file");
  // One subject, one banner, however many times the poll sees it.
  expect(raised[0].options?.tag).toBe("raiker-approval");
});

it("says nothing to the desktop about a decision the owner can already see", async () => {
  uiPrefs.desktop = true;
  const raised = stubNotifications("granted");
  setHidden(false);
  vi.spyOn(api, "approvals").mockResolvedValue([approval()]);

  render(ApprovalPrompt);

  expect(await screen.findByText("Approval needed")).toBeInTheDocument();
  expect(raised).toHaveLength(0);
});

it("respects the owner's preference even when the browser would allow it", async () => {
  uiPrefs.desktop = false;
  const raised = stubNotifications("granted");
  setHidden(true);
  vi.spyOn(api, "approvals").mockResolvedValue([approval()]);

  render(ApprovalPrompt);

  await new Promise((resolve) => setTimeout(resolve, 20));
  expect(raised).toHaveLength(0);
});

// Found live on 2026-09-28: docked bottom-right, the card covered the model
// picker and Send of a composer on the same corner of the screen.
it("rises above a composer it would cover, and stays in its corner otherwise", async () => {
  vi.spyOn(api, "approvals").mockResolvedValue([approval()]);
  Object.defineProperty(window, "innerWidth", { value: 1440, configurable: true });
  Object.defineProperty(window, "innerHeight", { value: 1000, configurable: true });
  render(ApprovalPrompt);
  const card = (await screen.findByText("Approval needed")).closest("section") as HTMLElement;
  expect(card.style.bottom).toBe("18px");

  const composer = document.createElement("div");
  composer.className = "composer-card";
  composer.getBoundingClientRect = () =>
    ({ top: 800, bottom: 980, left: 286, right: 1410, width: 1124, height: 180 }) as DOMRect;
  document.body.appendChild(composer);
  window.dispatchEvent(new Event("resize"));

  // 1000 − 800 + 12 = 212 above the bottom edge: clear of the composer.
  await waitFor(() => expect(card.style.bottom).toBe("212px"));
  composer.remove();
  window.dispatchEvent(new Event("resize"));
  await waitFor(() => expect(card.style.bottom).toBe("18px"));
});

// Found live on 2026-10-01: arriving on Chat with an approval waiting, the card
// was drawn before the composer mounted and covered its Send until the next
// one-second measurement.
it("rises above a composer that mounts after it, without waiting for a tick", async () => {
  vi.spyOn(api, "approvals").mockResolvedValue([approval()]);
  Object.defineProperty(window, "innerWidth", { value: 1440, configurable: true });
  Object.defineProperty(window, "innerHeight", { value: 1000, configurable: true });
  render(ApprovalPrompt);
  const card = (await screen.findByText("Approval needed")).closest("section") as HTMLElement;
  expect(card.style.bottom).toBe("18px");

  const composer = document.createElement("div");
  composer.className = "composer-card";
  composer.getBoundingClientRect = () =>
    ({ top: 800, bottom: 980, left: 286, right: 1410, width: 1124, height: 180 }) as DOMRect;
  // No resize: the page simply grows a composer, as a route does when it mounts.
  document.body.appendChild(composer);

  await waitFor(() => expect(card.style.bottom).toBe("212px"), { timeout: 300 });
  composer.remove();
});

// Found by the third 2026-09-28 round: the card covered Settings' Save changes,
// so a settings change could not be saved while an approval waited elsewhere.
it("rises above any bottom action bar that asks to be kept clear", async () => {
  vi.spyOn(api, "approvals").mockResolvedValue([approval()]);
  Object.defineProperty(window, "innerWidth", { value: 1440, configurable: true });
  Object.defineProperty(window, "innerHeight", { value: 1000, configurable: true });
  render(ApprovalPrompt);
  const card = (await screen.findByText("Approval needed")).closest("section") as HTMLElement;
  expect(card.style.bottom).toBe("18px");

  const saveBar = document.createElement("div");
  saveBar.setAttribute("data-dock-clear", "");
  saveBar.getBoundingClientRect = () =>
    ({ top: 900, bottom: 970, left: 540, right: 1410, width: 870, height: 70 }) as DOMRect;
  document.body.appendChild(saveBar);
  window.dispatchEvent(new Event("resize"));

  // 1000 − 900 + 12 = 112 above the bottom edge: clear of the save bar.
  await waitFor(() => expect(card.style.bottom).toBe("112px"));
  saveBar.remove();
  window.dispatchEvent(new Event("resize"));
  await waitFor(() => expect(card.style.bottom).toBe("18px"));
});

// Found live on 2026-09-28: the card stayed on screen over the Approvals page
// when the owner arrived there by a link, because the address was read once.
it("leaves the screen when the owner navigates to Approvals, and returns after", async () => {
  vi.spyOn(api, "approvals").mockResolvedValue([approval()]);
  window.location.hash = "#/new-chat";
  render(ApprovalPrompt);
  expect(await screen.findByText("Approval needed")).toBeTruthy();

  window.location.hash = "#/approvals";
  window.dispatchEvent(new HashChangeEvent("hashchange"));
  await waitFor(() => expect(screen.queryByText("Approval needed")).toBeNull());

  window.location.hash = "#/new-chat";
  window.dispatchEvent(new HashChangeEvent("hashchange"));
  expect(await screen.findByText("Approval needed")).toBeTruthy();
});

it("allows an exact command for this conversation, then approves this one (RU-07)", async () => {
  vi.spyOn(api, "approvals").mockResolvedValue([
    approval({ tool_name: "shell", capability: "shell_execution", target: "python3 -m unittest -q" }),
  ]);
  const grant = vi.spyOn(api, "putSessionCommandGrant").mockResolvedValue({
    session_id: "sess_1",
    commands: [["python3", "-m", "unittest", "-q"]],
    expires_at: "2026-11-25T08:00:00Z",
    revocable: true,
  });
  const resolve = vi.spyOn(api, "resolveApproval").mockResolvedValue({
    ok: true,
    approval_id: "ap_1",
    status: "approved",
    executes_action: true,
  } as never);
  render(ApprovalPrompt);

  await fireEvent.click(await screen.findByRole("button", { name: /Allow python3 -m unittest -q in this conversation/ }));
  await waitFor(() => expect(resolve).toHaveBeenCalled());
  expect(grant).toHaveBeenCalledWith("sess_1", {
    commands: [["python3", "-m", "unittest", "-q"]],
    timeout_seconds: 300,
    ttl_minutes: 480,
  });
});

it("offers no conversation grant for a command a shell would reinterpret", async () => {
  vi.spyOn(api, "approvals").mockResolvedValue([
    approval({ tool_name: "shell", capability: "shell_execution", target: "rm -rf build && ls" }),
  ]);
  render(ApprovalPrompt);
  expect(await screen.findByRole("button", { name: /Approve once/ })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /in this conversation/ })).toBeNull();
});

// The decision deck: moving through waiting decisions never decides one.
it("moves through the deck by arrows and keys without deciding anything", async () => {
  vi.spyOn(api, "approvals").mockResolvedValue([
    approval(),
    approval({ approval_id: "ap_2", tool_name: "run_command" }),
    approval({ approval_id: "ap_3", tool_name: "send_email" }),
  ]);
  const resolve = vi.spyOn(api, "resolveApproval");
  render(ApprovalPrompt);

  expect(await screen.findByText("1 of 3")).toBeInTheDocument();
  expect(screen.getByText("Write file")).toBeInTheDocument();
  await fireEvent.click(screen.getByRole("button", { name: "Next decision" }));
  expect(await screen.findByText("Run command")).toBeInTheDocument();
  expect(screen.getByText("2 of 3")).toBeInTheDocument();

  const deck = screen.getByRole("region", { name: "Approval needed" });
  await fireEvent.keyDown(deck, { key: "ArrowRight" });
  expect(await screen.findByText("Send email")).toBeInTheDocument();
  await fireEvent.keyDown(deck, { key: "ArrowRight" });
  expect(await screen.findByText("Write file")).toBeInTheDocument();

  expect(screen.getByText("1 of 3")).toBeInTheDocument();
  expect(resolve).not.toHaveBeenCalled();
});

it("decides the card in front, and the deck closes up", async () => {
  const listed = [
    approval(),
    approval({ approval_id: "ap_2", tool_name: "run_command" }),
  ];
  vi.spyOn(api, "approvals").mockImplementation(async () => [...listed]);
  const resolve = vi.spyOn(api, "resolveApproval").mockImplementation(async (id) => {
    listed.splice(listed.findIndex((item) => item.approval_id === id), 1);
    return { approval_id: id, status: "approved", resume: null } as never;
  });
  render(ApprovalPrompt);
  await fireEvent.click(await screen.findByRole("button", { name: "Next decision" }));
  expect(await screen.findByText("Run command")).toBeInTheDocument();
  await fireEvent.click(screen.getByRole("button", { name: "Don't do this" }));
  await waitFor(() => expect(resolve).toHaveBeenCalledWith("ap_2", expect.objectContaining({ approve: false })));
  expect(await screen.findByText("Write file")).toBeInTheDocument();
  expect(screen.queryByText(/of 2/)).toBeNull();
});

it("always allows a command by its first words, until revoked, then approves this one", async () => {
  vi.spyOn(api, "approvals").mockResolvedValue([
    approval({ tool_name: "shell", capability: "shell_execution", target: "npm test -- --watch" }),
  ]);
  vi.spyOn(contract, "alwaysAllowOffer").mockResolvedValue({ approval_id: "ap_1", kind: "command", subject: "npm test" });
  const made = vi.spyOn(contract, "createAlwaysAllow").mockResolvedValue({ ok: true } as never);
  const resolve = vi.spyOn(api, "resolveApproval").mockResolvedValue({
    ok: true, approval_id: "ap_1", status: "approved", executes_action: true,
  } as never);
  render(ApprovalPrompt);
  await fireEvent.click(await screen.findByRole("button", { name: /Always allow npm test …/ }));
  await waitFor(() => expect(resolve).toHaveBeenCalled());
  expect(made).toHaveBeenCalledWith("ap_1");
});

it("offers no Always allow when the server has nothing narrow enough", async () => {
  vi.spyOn(api, "approvals").mockResolvedValue([
    approval({ tool_name: "shell", capability: "shell_execution", target: "rm -rf build" }),
  ]);
  const asked = vi.spyOn(contract, "alwaysAllowOffer").mockResolvedValue({ approval_id: "ap_1", kind: null, subject: null });
  render(ApprovalPrompt);
  expect(await screen.findByRole("button", { name: /Approve once/ })).toBeInTheDocument();
  await waitFor(() => expect(asked).toHaveBeenCalled());
  expect(screen.queryByRole("button", { name: /Always allow/ })).toBeNull();
});
