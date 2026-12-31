// The phone layout and the other-device layout are two different answers. Each
// is checked on its own, so neither can start standing in for the other.
import { fireEvent, render, screen, waitFor, within } from "@testing-library/svelte";
import { afterEach, describe, expect, it, vi } from "vitest";
import AllPagesDialog from "./components/AllPagesDialog.svelte";
import ComputerSetup from "./components/ComputerSetup.svelte";
import HostControl from "./components/HostControl.svelte";
import NotesCanvas from "./components/NotesCanvas.svelte";
import NotesGraph from "./components/NotesGraph.svelte";
import Sidebar from "./components/Sidebar.svelte";
import Topbar from "./components/Topbar.svelte";
import { OPEN_HOST, hostSummary } from "./hostSummary.svelte";
import { NAV_ITEMS, PHONE_MORE_ITEMS, PHONE_SIDEBAR_ITEMS } from "./nav";
import { pendingApprovals } from "./pendingApprovals.svelte";
import { PHONE_QUERY } from "./phone.svelte";
import { COMPUTER_SECTION_IDS, SETTINGS_SECTIONS, listedSections } from "./settingsSections";
import { stubFetch } from "./test-helpers";
import McpView from "./views/McpView.svelte";
import SkillsView from "./views/SkillsView.svelte";
import Backups from "./views/settings/Backups.svelte";
import SettingsView from "./views/SettingsView.svelte";

const HOST = {
  state: "running", detail: "Raiker is running.", pid: 1, port: 8765, started_at: "2026-12-30T00:00:00Z",
  paused: false, paused_since: null, paused_reason: null, waiting: [],
  service: { supported: true, registered: false, mechanism: "launchd", label: "", path: null, note: "", runs_signed_out: false, owns_host: false },
  restartable: true, access: { state: "enabled", mode: "private", address: "https://10.0.0.2" },
};

const onPhone = () => vi.stubGlobal("matchMedia", (query: string) => ({
  matches: query === PHONE_QUERY || query.includes("1023px"), addEventListener: vi.fn(), removeEventListener: vi.fn(),
}));
const elsewhere = () => vi.stubGlobal("location", { ...window.location, hash: window.location.hash, hostname: "raiker.example" });

afterEach(() => {
  vi.unstubAllGlobals();
  window.location.hash = "";
  Object.assign(hostSummary, { label: "", tone: "neutral", trouble: "" });
  Object.assign(pendingApprovals, { items: null, reads: 0 });
});

describe("the phone's bar, menu and More", () => {
  it("keeps every page in the menu or in More, and in only one of them", () => {
    expect([...PHONE_SIDEBAR_ITEMS, ...PHONE_MORE_ITEMS].map((item) => item.id).sort())
      .toEqual(NAV_ITEMS.map((item) => item.id).sort());
  });

  it("carries navigation, STOP, the bell and More, in that order", async () => {
    onPhone();
    stubFetch({ "GET /api/host": HOST, "GET /api/notifications": [] });
    render(Topbar, { title: "Home", hint: "", compactNavigation: true, navigationOpen: false });
    const names = within(screen.getByRole("banner")).getAllByRole("button").map((button) => button.getAttribute("aria-label"));
    expect(names).toEqual(["Open navigation", "Stop all work (nothing is running)", "Notifications", "More pages and settings"]);
  });

  it("marks More, in words too, when the host is in trouble", async () => {
    onPhone();
    stubFetch({ "GET /api/host": { ...HOST, state: "paused", paused: true }, "GET /api/notifications": [] });
    render(Topbar, { title: "Home", hint: "", compactNavigation: true });
    expect(await screen.findByRole("button", { name: "More pages and settings (host: paused)" })).toBeInTheDocument();
  });

  it("gives Approvals a row that says how many wait", () => {
    onPhone();
    stubFetch({});
    pendingApprovals.items = [{ approval_id: "a1", is_expired: false }, { approval_id: "a2", is_expired: true }] as never;
    render(Sidebar, { current: "home", compact: true, drawerOpen: true });
    const nav = screen.getByRole("navigation", { name: "All navigation" });
    expect(within(nav).getByRole("link", { name: "Approvals (1 waiting on you)" })).toHaveAttribute("href", "#/approvals");
    expect(within(nav).queryByRole("link", { name: "Design" })).toBeNull();
  });

  it("opens the host and help from More, and leaves focus to what opens", async () => {
    onPhone();
    const onOpenHost = vi.fn();
    const onOpenHelp = vi.fn();
    const onClose = vi.fn();
    render(AllPagesDialog, { open: true, current: "home", onOpenHost, onOpenHelp, onClose });
    for (const item of PHONE_MORE_ITEMS) {
      expect(screen.getByRole("link", { name: item.label })).toHaveAttribute("href", `#/${item.id}`);
    }
    await fireEvent.click(screen.getByRole("button", { name: "Raiker host" }));
    await fireEvent.click(screen.getByRole("button", { name: "Help" }));
    expect(onOpenHost).toHaveBeenCalledOnce();
    expect(onOpenHelp).toHaveBeenCalledOnce();
    expect(onClose).toHaveBeenCalledTimes(2);
  });

  it("opens the host page from More and goes back there", async () => {
    onPhone();
    stubFetch({ "GET /api/host": HOST });
    const onBack = vi.fn();
    render(HostControl, { onBack });
    expect(screen.queryByRole("button", { name: /^Host/ })).toBeNull();
    await fireEvent(window, new CustomEvent(OPEN_HOST));
    const back = await screen.findByRole("button", { name: "Back to More" });
    await waitFor(() => expect(back).toHaveFocus());
    expect(screen.getByRole("button", { name: "Quit" })).toBeInTheDocument();
    await fireEvent.click(back);
    expect(onBack).toHaveBeenCalledOnce();
  });
});

describe("Settings on a phone", () => {
  it("is a list, then a section with a way back to its row", async () => {
    onPhone();
    stubFetch({ "GET /api/settings": { settings: {}, revision: "r", status: { vault: "missing", mfa_enrolled: false, username: "a" } } });
    window.location.hash = "#/settings";
    render(SettingsView, { props: { principal: "a" } });
    expect(screen.getAllByRole("button").map((row) => row.dataset.section).filter(Boolean)).toHaveLength(SETTINGS_SECTIONS.length);
    expect(screen.queryByRole("heading", { name: "General" })).toBeNull();
    await fireEvent.click(screen.getByRole("button", { name: "Backups" }));
    expect(await screen.findByRole("heading", { name: "Backups" })).toBeInTheDocument();
    expect(screen.queryByRole("navigation", { name: "Settings sections" })).toBeNull();
    const back = screen.getByRole("button", { name: "All settings" });
    await waitFor(() => expect(back).toHaveFocus());
    await fireEvent.click(back);
    await waitFor(() => expect(screen.getByRole("button", { name: "Backups" })).toHaveFocus());
  });

  it("opens the section an address names", async () => {
    onPhone();
    stubFetch({});
    window.location.hash = "#/settings?tab=backups";
    render(SettingsView, { props: { principal: "a", tab: "backups" } });
    expect(await screen.findByRole("heading", { name: "Backups" })).toBeInTheDocument();
  });
});

describe("another device, at any size", () => {
  it("offers Pause but not what the host refuses from there", async () => {
    elsewhere();
    stubFetch({ "GET /api/host": HOST });
    render(HostControl);
    await fireEvent.click(await screen.findByRole("button", { name: "Host: running" }));
    expect(await screen.findByText("Another device")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Pause" })).toBeEnabled();
    for (const name of ["Quit", "Restart", "Keep Raiker running"]) expect(screen.queryByRole("button", { name })).toBeNull();
    expect(screen.getByText("Quit and restart Raiker on the computer it runs on.")).toBeInTheDocument();
    expect(screen.getByTestId("host-access")).toHaveTextContent("The computer Raiker runs on, and other devices through your private network.");
  });

  it("leaves the computer's own settings out of the lists and says where they are", () => {
    expect(listedSections(false)).toEqual(SETTINGS_SECTIONS);
    expect(listedSections(true).filter((section) => COMPUTER_SECTION_IDS.includes(section.id))).toEqual([]);
    elsewhere();
    stubFetch({});
    render(SettingsView, { props: { principal: "a" } });
    const rail = screen.getByRole("navigation", { name: "Settings sections" });
    expect(within(rail).queryByRole("button", { name: "Advanced" })).toBeNull();
    expect(within(rail).getByRole("button", { name: "Security" })).toBeInTheDocument();
    expect(rail).toHaveTextContent("are on the computer Raiker runs on");
  });

  it("keeps Back up now and sends the move file to the computer", async () => {
    elsewhere();
    stubFetch({ "GET /api/backups": { backups: [] } });
    render(Backups);
    expect(await screen.findByRole("button", { name: "Back up now" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Make a move file" })).toBeNull();
    expect(screen.getByText(/make the move file on the computer it runs on/)).toBeInTheDocument();
  });

  it("puts long setup behind one line, and still allows it", async () => {
    elsewhere();
    stubFetch({ "GET /api/skills": { skills: [] } });
    render(SkillsView);
    expect(screen.queryByRole("button", { name: "Add a skill" })).toBeNull();
    expect(screen.getByText("Add skills on the computer Raiker runs on.")).toBeInTheDocument();
    await fireEvent.click(screen.getByRole("button", { name: "Add skills on this device" }));
    expect(screen.getByRole("button", { name: "Add a skill" })).toBeInTheDocument();
  });

  it("names the computer an MCP server runs on", async () => {
    elsewhere();
    stubFetch({});
    render(McpView);
    await fireEvent.click(await screen.findByRole("button", { name: "Add your own servers on this device" }));
    expect(screen.getByRole("heading", { name: "Add a server on the computer Raiker runs on" })).toBeInTheDocument();
    expect(screen.queryByText(/this computer/)).toBeNull();
  });

  it("opens setup that lives in a dialog directly", async () => {
    elsewhere();
    const onuse = vi.fn();
    render(ComputerSetup, { task: "Add models", name: "Add models", onuse });
    await fireEvent.click(screen.getByRole("button", { name: "Add models on this device" }));
    expect(onuse).toHaveBeenCalledOnce();
  });

  it("changes nothing on the computer itself", async () => {
    stubFetch({ "GET /api/skills": { skills: [] } });
    render(SkillsView);
    expect(screen.getByRole("button", { name: "Add a skill" })).toBeInTheDocument();
    expect(screen.queryByText(/on the computer Raiker runs on/)).toBeNull();
  });
});

describe("Notes on a phone", () => {
  it("draws the most-connected notes and lists them all", async () => {
    onPhone();
    const nodes = Array.from({ length: 20 }, (_, i) => ({ path: `n${i}.md`, name: `n${i}`, links_in: i ? 0 : 19 }));
    const edges = nodes.slice(1).map((node) => ({ source: node.path, target: "n0.md" }));
    stubFetch({ "GET /api/notes/graph": { nodes, edges, unresolved: [] } });
    render(NotesGraph);
    const drawing = await screen.findByRole("group", { name: "Note graph: 16 notes and 15 links" });
    expect(within(drawing).getAllByRole("link")).toHaveLength(16);
    const list = screen.getByRole("list", { name: "Notes by links" });
    expect(within(list).getAllByRole("link")).toHaveLength(8);
    await fireEvent.click(screen.getByRole("button", { name: "Show all 20 notes" }));
    expect(within(list).getAllByRole("link")).toHaveLength(20);
  });

  it("lets a finger pan over a card, picks it on a tap, and moves it by its handle", async () => {
    const board = { path: "b.canvas", name: "b", mtime: 1, document: { nodes: [{ id: "a", type: "text", text: "Tiles", x: 0, y: 0, width: 240, height: 120 }], edges: [] } };
    stubFetch({ "GET /api/notes/canvases": { canvases: [board] }, "GET /api/notes/canvas": board, "PUT /api/notes/canvas": board });
    render(NotesCanvas);
    const card = await screen.findByRole("group", { name: "Card: Tiles" });
    const touch = (type: string, x: number, y: number) => Object.assign(new MouseEvent(type, { bubbles: true, clientX: x, clientY: y }), { pointerType: "touch", pointerId: 1 });
    await fireEvent(card, touch("pointerdown", 10, 10));
    await fireEvent(card, touch("pointermove", 60, 60));
    expect(screen.queryByRole("button", { name: "Move Tiles" })).toBeNull();
    await fireEvent.click(card);
    const handle = screen.getByRole("button", { name: "Move Tiles" });
    await fireEvent(handle, touch("pointerdown", 10, 10));
    await fireEvent(handle, touch("pointermove", 110, 10));
    await fireEvent(handle, touch("pointerup", 110, 10));
    expect(screen.getByRole("status")).toHaveTextContent("Unsaved changes");
  });
});
