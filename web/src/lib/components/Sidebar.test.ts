// The full route list lives in the adaptive drawer so every governed route
// stays available when phone and tablet controls take over.
import { fireEvent, render, screen, waitFor, within } from "@testing-library/svelte";
import { afterEach, describe, expect, it, vi } from "vitest";
import Sidebar from "./Sidebar.svelte";
import { NAV_ITEMS, SIDEBAR_GROUPS } from "../nav";
import { stubFetch } from "../test-helpers";
import { pendingApprovals, publishPendingApprovals } from "../pendingApprovals.svelte";
import { toastState } from "../toast.svelte";
import type { ApprovalView } from "../apiTypes";

afterEach(() => {
  vi.unstubAllGlobals();
  localStorage.clear();
  window.location.hash = "";
});

describe("Sidebar navigation", () => {
  it("keeps every route labelled in the adaptive drawer", () => {
    render(Sidebar, { current: "new-chat" });
    const nav = screen.getByRole("navigation", { name: "All navigation" });
    expect(nav).toBeInTheDocument();
    // The rail carries the work you open many times an hour. Manage, Observe
    // and Support moved behind the gear — `NAV_GROUPS` still holds every one of
    // them, because routing resolves against that list, but a link to them is
    // drawn in the window rather than here.
    for (const item of SIDEBAR_GROUPS.flatMap((group) => group.items)) {
      expect(within(nav).getByRole("link", { name: item.label })).toBeInTheDocument();
    }
    const moved = NAV_ITEMS.filter(
      (item) => !SIDEBAR_GROUPS.some((g) => g.items.some((i) => i.id === item.id)),
    );
    expect(moved.map((item) => item.id)).toContain("models");
    for (const item of moved) {
      expect(within(nav).queryByRole("link", { name: item.label })).toBeNull();
    }
  });

  it("marks the active route for assistive tech", () => {
    render(Sidebar, { current: "memory" });
    const active = within(screen.getByRole("navigation", { name: "All navigation" })).getByRole("link", { name: "Memory" });
    expect(active).toHaveAttribute("aria-current", "page");
  });

  it("keeps work and the linked notebook in one quiet list", () => {
    render(Sidebar, { current: "memory" });
    const nav = screen.getByRole("navigation", { name: "All navigation" });
    expect(within(nav).getAllByRole("link").map((a) => a.getAttribute("aria-label")).filter(Boolean)).toEqual([
      "raiker home", "Home", "Chat", "Build", "Design", "Work", "Memory", "Notes",
    ]);
    expect(within(nav).getByRole("link", { name: "Memory" })).toHaveAttribute("aria-current", "page");
    // No disclosure groups, and no subtitle under the name.
    expect(within(nav).queryByRole("button", { name: "Knowledge" })).toBeNull();
    expect(within(nav).queryByText("Governed agent")).toBeNull();
  });

  it("draws every destination from the start, with no second More", () => {
    render(Sidebar, { current: "home" });
    const nav = screen.getByRole("navigation", { name: "All navigation" });
    for (const name of ["Design", "Memory", "Notes"]) {
      expect(within(nav).getByRole("link", { name })).toBeInTheDocument();
    }
    expect(within(nav).queryByRole("button", { name: "More" })).toBeNull();
  });

  // Collapsed used to mean gone. It is a rail now, so every destination the
  // sidebar carries is still reachable without bringing the labels back.
  it("keeps every link reachable at rail width", () => {
    render(Sidebar, { current: "memory", desktopOpen: false });
    const nav = screen.getByRole("navigation", { name: "All navigation" });
    expect(nav).not.toHaveAttribute("inert");
    for (const item of SIDEBAR_GROUPS.flatMap((group) => group.items)) {
      expect(within(nav).getByRole("link", { name: item.label })).toBeInTheDocument();
    }
  });

  // The rail carried two lines of standing prose: where the workspace
  // runs, and which licence the project ships under. Both are facts about the
  // installation, read once and never again, and both were repeated on every
  // page of the product. Locality is on the host panel; the licence is in
  // Settings → Updates with the version and channel it belongs beside.
  it("carries no licence or runtime prose in its footer", () => {
    render(Sidebar, { current: "new-chat" });
    const nav = screen.getByRole("navigation", { name: "All navigation" });
    expect(within(nav).queryByText("Local & loopback-only")).not.toBeInTheDocument();
    expect(within(nav).queryByText("Apache License, Version 2.0")).not.toBeInTheDocument();
  });

  // Design is a Work mode, so it has a permanent row beside its two
  // peers rather than being reachable only from the gear's window.
  it("gives all three Work modes a permanent row", () => {
    render(Sidebar, { current: "design" });
    const nav = screen.getByRole("navigation", { name: "All navigation" });
    for (const label of ["Chat", "Build", "Design"]) {
      expect(within(nav).getByRole("link", { name: label })).toBeInTheDocument();
    }
  });

  // At most two cues say which row is current. The gutter bar, the
  // accent text, the heavier weight and the word "Current" beside the group
  // name are gone; the tinted row and the filled glyph are what is left, and
  // they are the two that survive a rail with no labels.
  it("marks the current row with no more than two cues", () => {
    render(Sidebar, { current: "build" });
    const nav = screen.getByRole("navigation", { name: "All navigation" });
    expect(within(nav).queryByText("Current")).not.toBeInTheDocument();
    const active = within(nav).getByRole("link", { name: "Build" });
    expect(active.className).toContain("active");
    expect(active).toHaveAttribute("aria-current", "page");
  });

  it("closes controlled compact navigation with Escape", async () => {
    const onDrawerClose = vi.fn();
    render(Sidebar, { current: "new-chat", compact: true, drawerOpen: true, onDrawerClose });
    await Promise.resolve();
    await fireEvent.keyDown(document, { key: "Escape" });
    expect(onDrawerClose).toHaveBeenCalledOnce();
  });

  it("removes the closed compact drawer from keyboard navigation", async () => {
    vi.stubGlobal(
      "matchMedia",
      vi.fn().mockReturnValue({
        matches: true,
        addEventListener: vi.fn(),
        removeEventListener: vi.fn(),
      }),
    );
    const { rerender } = render(Sidebar, { current: "new-chat", compact: true, drawerOpen: false });

    const drawer = document.getElementById("all-navigation");
    expect(drawer).not.toBeNull();
    expect((drawer as HTMLElement).inert).toBe(true);
    expect(drawer).toHaveAttribute("aria-hidden", "true");

    await rerender({ current: "new-chat", compact: true, drawerOpen: true });
    expect((drawer as HTMLElement).inert).toBe(false);
    expect(drawer).not.toHaveAttribute("aria-hidden");
  });

  it("does not load or render recent chats in navigation", async () => {
    const fetchMock = stubFetch({});
    render(Sidebar, { current: "new-chat" });
    await Promise.resolve();
    expect(screen.queryByLabelText("Recent chats")).toBeNull();
    const requested = fetchMock.mock.calls.map(([url]) => String(url));
    expect(requested.some((url) => url.startsWith("/api/sessions"))).toBe(false);
    expect(requested.some((url) => url.startsWith("/api/projects"))).toBe(false);
  });
});

// QUI-C06 — the owner's five most recent chats sit under the Chat row.
describe("Sidebar recent chats", () => {
  const thread = (id: string, title: string, updated: string, kind = "chat") => ({
    session_id: id, title, kind, updated_at: updated, turn_count: 1, origin: "web", project_id: null,
    project_name: null, task_id: null, task_status: null, cadence: null, next_run_at: null,
    waiting_on: null, pinned: false, archived: false, tags: [],
  });

  it("lists the five newest chats, and no routine threads", async () => {
    stubFetch({
      "GET /api/work-threads": [
        thread("s1", "Oldest", "2026-10-01T00:00:00Z"),
        thread("s2", "Trip plan", "2026-10-02T00:00:00Z"),
        thread("s3", "Login bug", "2026-10-03T00:00:00Z"),
        thread("s4", "Proposal", "2026-10-04T00:00:00Z"),
        thread("s5", "Week plan", "2026-10-05T00:00:00Z"),
        thread("s6", "Newest", "2026-10-06T00:00:00Z"),
        thread("r1", "Overnight research", "2026-10-07T00:00:00Z", "routine"),
      ],
    });
    render(Sidebar, { current: "home" });
    const list = await screen.findByRole("list", { name: "Recent chats" });
    const links = within(list).getAllByRole("link");
    expect(links.map((link) => link.textContent)).toEqual(["Newest", "Week plan", "Proposal", "Login bug", "Trip plan"]);
    expect(links[0]).toHaveAttribute("href", "#/new-chat?session=s6");
  });

  it("draws no list at rail width", async () => {
    stubFetch({ "GET /api/work-threads": [thread("s1", "Proposal", "2026-10-01T00:00:00Z")] });
    render(Sidebar, { current: "home", desktopOpen: false });
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(screen.queryByRole("list", { name: "Recent chats" })).toBeNull();
  });
});


it("starts a fresh chat from the visible sidebar action", async () => {
  stubFetch({ "GET /api/work-threads": [] });
  render(Sidebar, { current: "memory" });
  await fireEvent.click(screen.getByRole("button", { name: "New chat" }));
  expect(window.location.hash).toMatch(/^#\/new-chat\?new=/);
});

it("marks only the selected recent conversation and follows session route updates", async () => {
  window.location.hash = "#/new-chat?session=s1";
  stubFetch({ "GET /api/work-threads": [
    { session_id: "s1", title: "Trip plan", kind: "chat", updated_at: "2026-12-03T10:00:00Z", archived: false },
    { session_id: "s2", title: "Draft proposal", kind: "chat", updated_at: "2026-12-03T11:00:00Z", archived: false },
  ] });
  render(Sidebar, { current: "new-chat" });
  const first = await screen.findByRole("link", { name: "Trip plan" });
  const second = screen.getByRole("link", { name: "Draft proposal" });
  expect(first).toHaveAttribute("aria-current", "page");
  expect(second).not.toHaveAttribute("aria-current");
  const { rememberSessionInRoute } = await import("../sessionRoute");
  rememberSessionInRoute("new-chat", "s2");
  await waitFor(() => expect(second).toHaveAttribute("aria-current", "page"));
  expect(first).not.toHaveAttribute("aria-current");
  expect(screen.getByRole("link", { name: "All chats" })).toHaveAttribute("href", "#/work?tab=threads");
});

it("shows Build work status and links a pending approval to its turn", async () => {
  const { recordRecentTurnStatus, recentTurnStatus } = await import("../recentTurnStatus.svelte");
  stubFetch({ "GET /api/work-threads": [
    { session_id: "status-build", title: "Fix report", origin: "build", kind: "chat", updated_at: "2026-12-03T10:00:00Z", archived: false },
  ] });
  render(Sidebar, { current: "home" });
  try {
    recordRecentTurnStatus("status-build", [{ streaming: true, error: null, response: null }]);
    expect(await screen.findByRole("link", { name: "Fix report Running" })).toHaveAttribute("href", "#/build?session=status-build");
    recordRecentTurnStatus("status-build", [{ streaming: false, error: null, response: { status: "needs_approval", turn_id: "t1" } }]);
    expect(await screen.findByRole("link", { name: "Fix report Waiting for approval" })).toHaveAttribute("href", "#/build?session=status-build&turn=t1");
    recordRecentTurnStatus("status-build", [{ streaming: false, error: null, response: { status: "failed", turn_id: "t1" } }]);
    expect(await screen.findByRole("link", { name: "Fix report Failed" })).toHaveAttribute("href", "#/build?session=status-build&turn=t1");
  } finally {
    recentTurnStatus.delete("status-build");
  }
});

it("says changes wait to be applied, rather than that the turn failed", async () => {
  const { recordRecentTurnStatus, recentTurnStatus, recordCopiesToApply } = await import("../recentTurnStatus.svelte");
  const copy = { session_id: "apply-build", created: ["a.py"], modified: [], deleted: [] };
  stubFetch({ "GET /api/work-threads": [
    { session_id: "apply-build", title: "Fix report", origin: "build", kind: "chat", updated_at: "2027-01-02T10:00:00Z", archived: false },
  ] });
  render(Sidebar, { current: "home" });
  try {
    recordRecentTurnStatus("apply-build", [{ streaming: false, error: null, response: { status: "failed", turn_id: "t1" } }]);
    recordCopiesToApply([copy]);
    expect(await screen.findByRole("link", { name: "Fix report Changes to apply" })).toHaveAttribute("href", "#/build?session=apply-build");
    // The copy is still being written while a turn runs.
    recordRecentTurnStatus("apply-build", [{ streaming: true, error: null, response: null }]);
    expect(await screen.findByRole("link", { name: "Fix report Running" })).toBeInTheDocument();
    // Applied or discarded: the turn's own ending shows again.
    recordRecentTurnStatus("apply-build", [{ streaming: false, error: null, response: { status: "failed", turn_id: "t1" } }]);
    recordCopiesToApply([{ ...copy, created: [] }]);
    expect(await screen.findByRole("link", { name: "Fix report Failed" })).toBeInTheDocument();
  } finally {
    recentTurnStatus.delete("apply-build");
    recordCopiesToApply([]);
  }
});

describe("Sidebar pinned and live chats", () => {
  const chat = (id: string, over: Record<string, unknown> = {}) => ({
    session_id: id, title: `Chat ${id}`, kind: "chat", updated_at: `2026-12-0${id}T10:00:00Z`, origin: "chat",
    pinned: false, archived: false, incognito: false, live_turn: null, ...over,
  });
  const LIVE = { turn_id: "t1", started_at: "2026-12-09T10:00:00Z", persona: "", model: "" };
  afterEach(() => { pendingApprovals.items = null; pendingApprovals.reads = 0; });

  it("lists pinned chats first and leaves out Incognito and archived ones", async () => {
    stubFetch({ "GET /api/work-threads": [
      chat("1", { pinned: true, origin: "build" }), chat("5"), chat("4", { incognito: true }), chat("3", { archived: true }), chat("2"),
    ] });
    render(Sidebar, { current: "home" });
    const pinned = await screen.findByRole("list", { name: "Pinned chats" });
    expect(within(pinned).getAllByRole("link").map((link) => link.getAttribute("href"))).toEqual(["#/build?session=1"]);
    const recent = screen.getByRole("list", { name: "Recent chats" });
    expect(within(recent).getAllByRole("link").map((link) => link.textContent)).toEqual(["Chat 5", "Chat 2"]);
    expect(pinned.compareDocumentPosition(recent) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("stays seven rows long however many are pinned", async () => {
    stubFetch({ "GET /api/work-threads": ["1", "2", "3", "4", "5", "6"].map((id) => chat(id, { pinned: true })).concat(["7", "8", "9"].map((id) => chat(id))) });
    render(Sidebar, { current: "home" });
    expect(within(await screen.findByRole("list", { name: "Pinned chats" })).getAllByRole("link")).toHaveLength(5);
    expect(within(screen.getByRole("list", { name: "Recent chats" })).getAllByRole("link")).toHaveLength(2);
  });

  it("draws nothing when there are no chats or they could not be read", async () => {
    stubFetch({ "GET /api/work-threads": [] });
    const empty = render(Sidebar, { current: "home" });
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(screen.queryByRole("link", { name: "All chats" })).toBeNull();
    empty.unmount();
    stubFetch({ "GET /api/work-threads": { __status: 500 } });
    render(Sidebar, { current: "home" });
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(screen.queryByRole("heading", { name: "Recent chats" })).toBeNull();
  });

  it("pins from the row and keeps the keyboard on it", async () => {
    const table: Record<string, unknown> = { "GET /api/work-threads": [chat("1")], "PUT /api/sessions/1/pin": { ok: true, session_id: "1", pinned: true } };
    const fetchMock = stubFetch(table);
    render(Sidebar, { current: "home" });
    const pin = await screen.findByRole("button", { name: "Pin Chat 1" });
    table["GET /api/work-threads"] = [chat("1", { pinned: true })];
    await fireEvent.click(pin);
    await waitFor(() => expect(screen.getByRole("button", { name: "Unpin Chat 1" })).toHaveFocus());
    const sent = fetchMock.mock.calls.find(([url]) => String(url).includes("/pin"));
    expect(JSON.parse(String(sent?.[1]?.body))).toEqual({ pinned: true });
  });

  it("says so and changes nothing when a pin is refused", async () => {
    stubFetch({ "GET /api/work-threads": [chat("1")], "PUT /api/sessions/1/pin": { __status: 403, detail: { reason_code: "session_not_found" } } });
    render(Sidebar, { current: "home" });
    await fireEvent.click(await screen.findByRole("button", { name: "Pin Chat 1" }));
    await waitFor(() => expect(toastState.current?.message).toContain("The chat was not pinned"));
    expect(screen.getByRole("button", { name: "Pin Chat 1" })).toBeInTheDocument();
  });

  it("marks a turn another window runs, and what waits on the owner, in words", async () => {
    const table: Record<string, unknown> = { "GET /api/work-threads": [chat("1", { live_turn: LIVE }), chat("2")] };
    stubFetch(table);
    render(Sidebar, { current: "home" });
    expect(await screen.findByRole("link", { name: "Chat 1 Running" })).toHaveAttribute("data-state", "running");
    const waiting = (tool: string) => [{ approval_id: "a1", session_id: "2", turn_id: "t2", tool_name: tool, is_expired: false }] as unknown as ApprovalView[];
    publishPendingApprovals(waiting("write_file"));
    expect(await screen.findByRole("link", { name: "Chat 2 Waiting for approval" })).toHaveAttribute("href", "#/new-chat?session=2&turn=t2");
    publishPendingApprovals(waiting("ask_owner_question"));
    expect(await screen.findByRole("link", { name: "Chat 2 Waiting for your answer" })).toHaveAttribute("data-state", "waiting");
    // The shell's own read of the queue is what brings a finished turn's label down.
    table["GET /api/work-threads"] = [chat("1"), chat("2")];
    publishPendingApprovals([]);
    expect(await screen.findByRole("link", { name: "Chat 1" })).not.toHaveAttribute("data-state");
    expect(screen.getByRole("link", { name: "Chat 2" })).toBeInTheDocument();
  });
});
