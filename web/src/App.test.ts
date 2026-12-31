import { fireEvent, render, screen, waitFor, within } from "@testing-library/svelte";
import { afterEach, describe, expect, it, vi } from "vitest";
import { toastState } from "./lib/toast.svelte";
import { resetBeside } from "./lib/besideChat.svelte";
import App from "./App.svelte";
import { BOOTSTRAP_ROUTES, stubFetch } from "./lib/test-helpers";

afterEach(() => {
  vi.unstubAllGlobals();
  window.location.hash = "";
  localStorage.removeItem("raiker.navigation.desktop");
  resetBeside();
});

// Drive the lock screen: fill credentials and submit so the app shell mounts.
async function signIn() {
  await waitFor(() => expect(screen.getByLabelText("Username")).toBeInTheDocument());
  await fireEvent.input(screen.getByLabelText("Username"), { target: { value: "owner" } });
  await fireEvent.input(screen.getByLabelText("Password"), { target: { value: "pw" } });
  await fireEvent.click(screen.getByRole("button", { name: "Unlock Raiker" }));
}

describe("App shell", () => {
  it("reflows and persists the desktop navigation preference", async () => {
    stubFetch(BOOTSTRAP_ROUTES);
    render(App);
    await signIn();
    const toggle = await screen.findByRole("button", { name: "Collapse navigation" });
    await fireEvent.click(toggle);
    expect(screen.getByRole("button", { name: "Expand navigation" })).toHaveAttribute("aria-expanded", "false");
    expect(document.querySelector(".app-shell")).toHaveAttribute("data-navigation-open", "false");
    // Collapsed is a rail, not a disappearance: the icons stay on screen and
    // stay clickable, so nothing here may be hidden from assistive tech.
    const railNavigation = document.getElementById("all-navigation") as HTMLElement;
    expect(railNavigation).not.toHaveAttribute("aria-hidden");
    expect(railNavigation.inert).toBe(false);
    expect(railNavigation.className).toContain("desktop-hidden");
    expect(localStorage.getItem("raiker.navigation.desktop")).toBe("false");
  });
  // The 20s is the test's own timeout, and it has to be larger than the 10s
  // below or the wait can never be reached: vitest's default is 5s, so raising
  // only the `findByRole` timeout left the intended fix inert and this test
  // still failing at five seconds under a loaded machine. Found on 2026-09-04
  // with the Python suite running beside it.
  it("routes a first owner into resumable model setup", { timeout: 20_000 }, async () => {
    stubFetch({
      ...BOOTSTRAP_ROUTES,
      "GET /api/setup": { owner_principal_id: "prin_owner", status: "required", stage: "model", selected_profile_id: null, selected_model: null, model_deferred: false, privacy_mode: null, privacy_acknowledged_at: null, backup_mode: "later", backup_target: null, backup_verified_at: null, background_service_enabled: false, created_at: null, updated_at: null },
    });
    render(App);
    await signIn();
    // The setup route is a lazily imported chunk, so this waits on a dynamic
    // import rather than on a render. Testing Library's one-second default is
    // enough on an idle machine and not under a full-suite run, which made this
    // the only intermittently failing assertion in the suite.
    expect(
      await screen.findByRole(
        "heading",
        { name: "Where should I think?" },
        { timeout: 10_000 },
      ),
    ).toBeInTheDocument();
    expect(window.location.hash).toBe("#/model-setup");
  });
  it("signs in, then shows the runtime status and grouped navigation", async () => {
    stubFetch(BOOTSTRAP_ROUTES);
    render(App);
    await signIn();
    await waitFor(() => {
      expect(screen.getByRole("navigation", { name: /all navigation/i })).toBeInTheDocument();
    });
    // Grouped nav with every governed surface reachable.
    const nav = screen.getByRole("navigation", { name: /all navigation/i });
    expect(nav).toBeInTheDocument();
    for (const label of ["Home", "Chat", "Build", "Work"]) {
      expect(within(nav).getByRole("link", { name: new RegExp(`^${label}$`, "i") })).toBeInTheDocument();
    }
    // The rail has no "More" of its own: the top bar's is the only one.
    expect(within(nav).queryByRole("button", { name: "More" })).toBeNull();
    // Manage, Observe and Support left the rail for the gear's window. They are
    // still routes — `nav.ts` still holds them — but the sidebar no longer
    // carries a standing row for work that happens on a handful of days.
    //
    // and neither do Approvals and Messaging. Nine peers in one group
    // asked the owner to learn nine product nouns before starting. Approvals is
    // a counted button in the top bar, which is *more* available than a sidebar
    // row; Messaging is reached from the gear or the palette, and both are
    // still live routes.
    //
    // the three Work modes took Design back out of this list: it is a Work mode, so it is on
    // the rail and in the top bar's mode switch beside Chat and Build.
    for (const label of [
      "Permissions", "Models", "Connections", "Diagnostics", "Settings",
      "Approvals", "Threads", "Tasks", "Projects", "Knowledge Map", "Messaging",
    ]) {
      expect(within(nav).queryByRole("link", { name: new RegExp(`^${label}$`, "i") })).toBeNull();
    }
    await fireEvent.click(screen.getByRole("button", { name: "More pages and settings" }));
    const pages = await screen.findByRole("dialog", { name: /^more$/i });
    for (const label of [
      "Permissions", "Models", "Connections", "Diagnostics",
      "Approvals",
    ]) {
      expect(within(pages).getByRole("link", { name: new RegExp(`^${label}$`, "i") })).toBeInTheDocument();
    }
    // REM-POPUP-01 — the control is `More`, and Settings is reachable from it
    // directly. The trigger used to be a gear, which promises the settings
    // screen, opening a window that listed every page *except* Settings: its
    // sections were there, the destination itself was deliberately omitted. A
    // gear that cannot open Settings is the clearest form of this finding.
    const settings = within(pages).getByRole("link", { name: /^settings/i });
    expect(settings).toHaveAttribute("href", "#/settings");
    // The sections stay, because "where is that setting" is the other question
    // this window answers and a deep link is the shorter road to it.
    expect(
      within(pages).getByRole("link", { name: /^security$/i }),
    ).toHaveAttribute("href", "#/settings?tab=security");
    // The acting principal and mode are surfaced, honestly, from the API — the runtime
    // mode identifier is shown as a plain-English name, not the raw code.
    expect(screen.queryByText("prin_owner")).not.toBeInTheDocument();
    expect(screen.queryByText("Runtime ready")).not.toBeInTheDocument();
    expect(screen.queryByText("Local single user runtime")).not.toBeInTheDocument();
  });

  it("leaves focus on a tab when the tab only changes the page's hash", async () => {
    stubFetch(BOOTSTRAP_ROUTES);
    render(App);
    await signIn();
    const nav = await screen.findByRole("navigation", { name: /all navigation/i });
    await fireEvent.click(within(nav).getByRole("link", { name: "Home" }));
    await waitFor(() => expect(window.location.hash).toContain("#/home"));

    const strip = document.createElement("div");
    strip.setAttribute("role", "tablist");
    const tab = document.createElement("button");
    tab.setAttribute("role", "tab");
    strip.append(tab);
    document.getElementById("main")!.append(strip);
    tab.focus();
    window.location.hash = "#/home?tab=second";
    window.dispatchEvent(new HashChangeEvent("hashchange"));
    expect(document.activeElement).toBe(tab);

    window.location.hash = "#/memory";
    window.dispatchEvent(new HashChangeEvent("hashchange"));
    expect(document.activeElement).toBe(document.getElementById("main"));
    strip.remove();
  });

  it("keeps an unsent chat draft while visiting another route", async () => {
    stubFetch(BOOTSTRAP_ROUTES);
    render(App);
    await signIn();

    const nav = await screen.findByRole("navigation", { name: /all navigation/i });
    await fireEvent.click(within(nav).getByRole("link", { name: "Chat" }));
    const prompt = await screen.findByLabelText("Prompt");
    await fireEvent.input(prompt, { target: { value: "Keep this draft" } });

    await fireEvent.click(within(nav).getByRole("link", { name: "Memory" }));
    await screen.findByRole("heading", { name: /memory/i });

    await fireEvent.click(within(nav).getByRole("link", { name: "Chat" }));
    expect(await screen.findByLabelText("Prompt")).toHaveValue("Keep this draft");
  });

  it("loads a saved session after Chat has been retained off-route", async () => {
    stubFetch({
      ...BOOTSTRAP_ROUTES,
      "GET /api/sessions/sess_hist": {
        session: {
          session_id: "sess_hist",
          title: "Prior chat",
          status: "open",
          created_at: "2026-07-10T00:00:00Z",
          updated_at: "2026-07-10T00:01:00Z",
          turn_count: 1,
        },
        turns: [
          {
            turn_id: "turn_1",
            session_id: "sess_hist",
            turn_type: "prompt",
            status: "completed",
            prompt_text: "saved session prompt",
            created_at: "2026-07-10T00:00:00Z",
            completed_at: "2026-07-10T00:00:10Z",
            summary: "saved session answer",
          },
        ],
      },
    });
    render(App);
    await signIn();

    const nav = await screen.findByRole("navigation", { name: /all navigation/i });
    await fireEvent.click(within(nav).getByRole("link", { name: "Chat" }));
    await screen.findByLabelText("Prompt");
    await fireEvent.click(within(nav).getByRole("link", { name: "Memory" }));
    await screen.findByRole("heading", { name: /memory/i });

    window.location.hash = "#/new-chat?session=sess_hist";
    expect(await screen.findByText("saved session prompt")).toBeInTheDocument();
    expect(screen.getByText("saved session answer")).toBeInTheDocument();
  });

  it.skip("refreshes the topbar model chip after a selection on the Models view", async () => {
    const profileBase = {
      default_state: "disabled",
      local_only: true,
      requires_network: false,
      endpoint_kind: "local",
      requires_egress_policy: false,
      requires_budget_policy: false,
      runtime_gate: null,
      off_machine: false,
      prompt_cache_ttl: null,
    };
    const modelsBase = {
      current_profile_id: null,
      current_model: null,
      advisor_profile_id: null,
      advisor_model_gate_state: "enabled_runtime",
      hosted_model_gate_state: "enabled_runtime",
      private_network_model_gate_state: "enabled_runtime",
      remote_profile_count: 0,
      fallback_sequence: [],
      no_silent_hosted_fallback: true,
    };
    // The selection flips server-side after the PUT; GET /api/models must be
    // re-read by the shell for the chip to change.
    let selected = "raiker-local-llama-cpp";
    const mock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
      const path = url.split("?")[0];
      const method = (init?.method ?? "GET").toUpperCase();
      if (method === "PUT" && path.includes("/api/model-selection")) {
        selected = "ollama-local-openai-compatible";
        return {
          ok: true,
          status: 200,
          json: async () => ({ ok: true, profile_id: selected, model: "gemma4:31b-cloud" }),
        } as Response;
      }
      if (method === "GET" && path.endsWith("/api/models")) {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            ...modelsBase,
            profiles: [
              {
                ...profileBase,
                profile_id: "raiker-local-llama-cpp",
                provider: "llama.cpp",
                model: "local-gguf",
                selected: selected === "raiker-local-llama-cpp",
              },
              {
                ...profileBase,
                profile_id: "ollama-local-openai-compatible",
                provider: "ollama",
                model: "gemma4:31b-cloud",
                selected: selected === "ollama-local-openai-compatible",
              },
            ],
            current_profile_id: selected,
          }),
        } as Response;
      }
      const key = `${method} ${path}`;
      for (const routeKey of Object.keys(BOOTSTRAP_ROUTES)) {
        if (key.endsWith(routeKey.split(" ")[1]) && key.startsWith(routeKey.split(" ")[0])) {
          return { ok: true, status: 200, json: async () => BOOTSTRAP_ROUTES[routeKey] } as Response;
        }
      }
      return {
        ok: false,
        status: 404,
        json: async () => ({ detail: { reason_code: `unrouted:${key}` } }),
      } as Response;
    });
    vi.stubGlobal("fetch", mock);

    window.location.hash = "#/models";
    render(App);
    await signIn();
    await waitFor(() => {
      expect(screen.getByText(/Local · llama.cpp/)).toBeInTheDocument();
    });

    // Select the Ollama profile on the Models view; the topbar chip must follow.
    await waitFor(() => expect(screen.getAllByText("Select").length).toBeGreaterThan(0));
    await fireEvent.click(screen.getAllByText("Select")[0]);
    await waitFor(() => {
      expect(screen.getByText(/Local · Ollama/)).toBeInTheDocument();
    });
  });

  it("asks nothing of a stale cookie but whether it still signs anyone in", async () => {
    // A reset or reinstalled workspace on the same host leaves Raiker's readable
    // CSRF cookie behind. Until the boot probe answers, that cookie looks like a
    // session, and the background readiness check used to ask for the model
    // list on the lock screen — a 401 in the console on every such load.
    document.cookie = "raiker_csrf=stale-from-an-earlier-workspace; path=/";
    const mock = stubFetch({
      ...BOOTSTRAP_ROUTES,
      "GET /api/auth/session-state": { principal_id: null },
    });
    render(App);
    await waitFor(() => expect(screen.getByLabelText("Username")).toBeInTheDocument());
    await new Promise((resolve) => setTimeout(resolve, 50));
    const paths = mock.mock.calls.map((call) => String(call[0]).split("?")[0]);
    expect(paths).toContain("/api/auth/session-state");
    expect(paths).not.toContain("/api/models");
    document.cookie = "raiker_csrf=; path=/; expires=Thu, 01 Jan 1970 00:00:00 GMT";
  });

  it("shows an honest auth error at the lock screen when the API is unreachable", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        throw new Error("connection refused");
      }),
    );
    render(App);
    await signIn();
    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent(/sign-in failed/i);
    });
  });

  // Quick Entry before sign-in — the small window says what is needed and
  // opens the main window, rather than squeezing the lock screen into it.
  it("asks Quick Entry to sign in first and opens the main window for it", async () => {
    window.location.hash = "#/quick-entry";
    const showMainWindow = vi.fn();
    (window as unknown as { raikerDesktop: unknown }).raikerDesktop = {
      bridgeVersion: 1,
      platform: "linux",
      onCommand: () => () => {},
      setTitleBarColours: () => {},
      focusWindow: () => {},
      showMainWindow,
    };
    stubFetch({});
    try {
      render(App);
      expect(await screen.findByText("Sign in to Raiker first.")).toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "Unlock Raiker" })).toBeNull();
      await fireEvent.click(screen.getByRole("button", { name: "Open Raiker" }));
      expect(showMainWindow).toHaveBeenCalledOnce();
    } finally {
      delete (window as unknown as { raikerDesktop?: unknown }).raikerDesktop;
      window.location.hash = "";
    }
  });

  it("keeps the workspace locked when bootstrap fails after sign-in", async () => {
    stubFetch({ "POST /api/auth/login": BOOTSTRAP_ROUTES["POST /api/auth/login"] });
    render(App);
    await signIn();
    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent(/raiker could not be checked/i);
    });
    expect(screen.queryByRole("navigation", { name: /all navigation/i })).not.toBeInTheDocument();
    expect(screen.getByText(/I cannot reach Raiker/i)).toBeInTheDocument();
  });

  it("opens the workspace by itself once a failed check passes", async () => {
    stubFetch({ "POST /api/auth/login": BOOTSTRAP_ROUTES["POST /api/auth/login"] });
    render(App);
    await signIn();
    await screen.findByText(/raiker could not be checked/i);
    stubFetch(BOOTSTRAP_ROUTES);
    expect(await screen.findByRole("navigation", { name: /all navigation/i }, { timeout: 4000 })).toBeInTheDocument();
  });
});


it.each(["palette", "desktop"])("starts a fresh conversation from %s instead of continuing the previous chat", async (entry) => {
  window.location.hash = "#/new-chat?session=prior";
  stubFetch({ ...BOOTSTRAP_ROUTES, "GET /api/sessions/prior": {
    session: { session_id: "prior", title: "Previous conversation" },
    turns: [{ turn_id: "previous-turn", session_id: "prior", turn_type: "prompt", status: "completed",
      prompt_text: "Previous question", summary: "Previous answer", created_at: "2026-12-03T10:00:00Z", completed_at: "2026-12-03T10:00:01Z" }],
    parked_approvals: [],
  } });
  render(App);
  await signIn();
  await screen.findByText("Previous answer");
  await fireEvent.input(screen.getByLabelText("Prompt"), { target: { value: "Unsent draft for previous chat" } });
  if (entry === "desktop") {
    const { handleDesktopCommand } = await import("./lib/desktopShell");
    handleDesktopCommand("new-chat");
  } else {
    await fireEvent.keyDown(window, { key: "k", ctrlKey: true });
    const search = await screen.findByRole("textbox", { name: /search everything/i });
    await fireEvent.input(search, { target: { value: "New chat" } });
    await fireEvent.click(screen.getByRole("option", { name: /^New chat/ }));
  }
  await waitFor(() => expect(screen.queryByText("Previous answer")).not.toBeInTheDocument());
  expect(screen.getByLabelText("Prompt")).toHaveValue("");
  expect(window.location.hash).not.toContain("session=prior");
});


it("starts a new Build conversation from the palette", async () => {
  window.location.hash = "#/build?session=prior-build";
  stubFetch({ ...BOOTSTRAP_ROUTES, "GET /api/sessions/prior-build": {
    session: { session_id: "prior-build", title: "Previous build" },
    turns: [{ turn_id: "previous-build-turn", session_id: "prior-build", turn_type: "prompt", status: "completed",
      prompt_text: "Previous build request", summary: "Previous build answer", created_at: "2026-12-03T10:00:00Z", completed_at: "2026-12-03T10:00:01Z" }],
    parked_approvals: [],
  } });
  render(App);
  await signIn();
  await screen.findByText("Previous build answer", {}, { timeout: 10_000 });
  await fireEvent.keyDown(window, { key: "k", ctrlKey: true });
  const search = await screen.findByRole("textbox", { name: /search everything/i });
  await fireEvent.input(search, { target: { value: "New build session" } });
  await fireEvent.click(screen.getByRole("option", { name: /^New build session/ }));
  await waitFor(() => expect(screen.queryByText("Previous build answer")).not.toBeInTheDocument());
  expect(await screen.findByLabelText("Describe the change")).toHaveValue("");
  expect(window.location.hash).not.toContain("session=prior-build");
  // It loads the whole Build page, which is slow while other suites run.
}, 20_000);


function runningChatSetup() {
  window.location.hash = "#/new-chat";
  const ready = { profile_id: "test-ready", provider: "ollama", model: "test-model", selected: true, configured: true, ready: true, readiness_state: "ready" };
  stubFetch({ ...BOOTSTRAP_ROUTES, "GET /api/models": { profiles: [ready], chat_profiles: [ready] },
    "GET /api/work-threads": [
      { session_id: "working-session", title: "Current work", kind: "chat", archived: false, updated_at: "2026-12-03T11:00:00Z" },
      { session_id: "other-session", title: "Other conversation", kind: "chat", archived: false, updated_at: "2026-12-03T10:00:00Z" },
    ],
    "GET /api/sessions/other-session": { session: { session_id: "other-session", title: "Other conversation", incognito: false }, turns: [] },
    "GET /api/sessions/working-session": { session: { session_id: "working-session", title: "Current work", incognito: false }, turns: [] },
  });
}

const workingFinal = (message: string): import("./lib/apiTypes").StreamEvent => ({ kind: "final", text: "", event_type: "", payload: {}, session_id: "working-session", response: {
  request_id: "request-working", session_id: "working-session", turn_id: "turn-working", status: "completed", message,
  events_path: null, checkpoint_path: null, approval: null, last_event_id: null, client: null, content_parts: [], schema_version: "1.0",
} });

async function startWorkingTurn() {
  const modelApi = await import("./lib/api");
  const handle: { emit: (event: import("./lib/apiTypes").StreamEvent) => void; finish: () => void } = { emit: () => {}, finish: () => {} };
  const stream = vi.spyOn(modelApi, "streamPrompt").mockImplementation(async (_body, onEvent) => {
    handle.emit = onEvent;
    onEvent({ kind: "lifecycle", text: "", event_type: "model_request_started", payload: {}, session_id: "working-session", response: null });
    await new Promise<void>((resolve) => { handle.finish = resolve; });
  });
  render(App);
  await signIn();
  await fireEvent.input(await screen.findByLabelText("Prompt"), { target: { value: "Keep working in this chat" } });
  await fireEvent.click(screen.getByRole("button", { name: "Send" }));
  await waitFor(() => expect(stream).toHaveBeenCalled());
  await waitFor(() => expect(window.location.hash).toContain("session=working-session"));
  return { stream, handle };
}

// Per-conversation ownership, after a reference agent's desktop: a running turn
// belongs to its conversation, so another one opens at once and the first
// keeps running out of view.
it("opens another conversation while a turn runs, and the running one comes back live", async () => {
  runningChatSetup();
  const { stream, handle } = await startWorkingTurn();
  try {
    window.location.hash = "#/new-chat?session=other-session";
    await waitFor(() => expect(screen.getByRole("link", { name: "Other conversation" })).toHaveAttribute("aria-current", "page"));
    expect(screen.queryByRole("button", { name: "Open when finished" })).toBeNull();
    expect(screen.queryByText("Keep working in this chat")).toBeNull();
    expect(screen.getByRole("link", { name: "Current work Running" })).not.toHaveAttribute("aria-current");

    window.location.hash = "#/new-chat?session=working-session";
    expect(await screen.findByText("Keep working in this chat")).toBeInTheDocument();
    handle.emit(workingFinal("The original work finished."));
    handle.finish();
    expect(await screen.findByText("The original work finished.")).toBeInTheDocument();
  } finally { stream.mockRestore(); }
});

it("a turn finishing out of view leaves the open conversation alone and says so", async () => {
  runningChatSetup();
  const { stream, handle } = await startWorkingTurn();
  try {
    window.location.hash = "#/new-chat?session=other-session";
    await waitFor(() => expect(screen.getByRole("link", { name: "Other conversation" })).toHaveAttribute("aria-current", "page"));
    handle.emit(workingFinal("The original work finished."));
    handle.finish();
    await waitFor(() => expect(toastState.current?.message).toMatch(/finished\.$/));
    expect(window.location.hash).toContain("session=other-session");
    expect(screen.queryByText("The original work finished.")).toBeNull();
    await waitFor(() => expect(screen.getByRole("link", { name: "Current work" })).toBeInTheDocument());
  } finally { stream.mockRestore(); }
});

// Pin beside — one more conversation next to the main one, with its own turn.
it("pins a conversation beside the main one, runs it there, and makes it main", async () => {
  runningChatSetup();
  const modelApi = await import("./lib/api");
  const handle: { emit: (event: import("./lib/apiTypes").StreamEvent) => void; finish: () => void } = { emit: () => {}, finish: () => {} };
  const stream = vi.spyOn(modelApi, "streamPrompt").mockImplementation(async (body, onEvent) => {
    handle.emit = onEvent;
    expect(body.session_id).toBe("other-session");
    onEvent({ kind: "lifecycle", text: "", event_type: "model_request_started", payload: {}, session_id: "other-session", response: null });
    await new Promise<void>((resolve) => { handle.finish = resolve; });
  });
  try {
    render(App);
    await signIn();
    await fireEvent.click(await screen.findByRole("button", { name: "Open Other conversation beside" }));
    const pane = await screen.findByRole("complementary", { name: "Pinned conversation" });
    await waitFor(() => expect(screen.getAllByLabelText("Prompt")).toHaveLength(2));

    await fireEvent.input(within(pane).getByLabelText("Prompt"), { target: { value: "Work beside" } });
    await fireEvent.click(within(pane).getByRole("button", { name: "Send" }));
    await waitFor(() => expect(stream).toHaveBeenCalledTimes(1));
    expect(await within(pane).findByText("Work beside")).toBeInTheDocument();
    // The main Chat and the address bar are the main conversation's alone.
    expect(within(screen.getByRole("main")).queryByText("Work beside")).toBeNull();
    expect(window.location.hash).not.toContain("other-session");

    // Make main: the running turn moves with its conversation.
    await fireEvent.click(within(pane).getByRole("button", { name: "Make main" }));
    await waitFor(() => expect(window.location.hash).toContain("session=other-session"));
    expect(await within(screen.getByRole("main")).findByText("Work beside")).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("complementary", { name: "Pinned conversation" })).toBeNull());
    handle.emit({ ...workingFinal("Done beside."), session_id: "other-session", response: { ...(workingFinal("").response as object), session_id: "other-session", message: "Done beside." } as never });
    handle.finish();
    expect(await within(screen.getByRole("main")).findByText("Done beside.")).toBeInTheDocument();
  } finally { stream.mockRestore(); }
});

it("on a narrow window the two conversations are tabs, one shown at a time", async () => {
  runningChatSetup();
  render(App);
  await signIn();
  await fireEvent.click(await screen.findByRole("button", { name: "Open Other conversation beside" }));
  await screen.findByRole("complementary", { name: "Pinned conversation" });
  const tabs = screen.getByRole("tablist", { name: "Conversations on screen" });
  const main = within(tabs).getByRole("tab", { name: "Main" });
  const beside = within(tabs).getByRole("tab", { name: "Pinned beside" });
  // Opening beside shows the pinned one; the layout's media rule hides the
  // other by this marker (checked at width in the mocked browser suite).
  const row = document.querySelector(".work-row.split") as HTMLElement;
  expect(beside).toHaveAttribute("aria-selected", "true");
  expect(row.dataset.focus).toBe("beside");
  await fireEvent.click(main);
  expect(main).toHaveAttribute("aria-selected", "true");
  expect(beside).toHaveAttribute("aria-selected", "false");
  expect(row.dataset.focus).toBe("main");
  // Closing the pane takes its tabs with it.
  await fireEvent.click(screen.getByRole("button", { name: "Close pinned conversation" }));
  await waitFor(() => expect(screen.queryByRole("tablist", { name: "Conversations on screen" })).toBeNull());
});

it("closing the pinned conversation mid-turn leaves its turn running", async () => {
  runningChatSetup();
  const modelApi = await import("./lib/api");
  let aborted = false;
  const handle: { emit: (event: import("./lib/apiTypes").StreamEvent) => void; finish: () => void } = { emit: () => {}, finish: () => {} };
  const stream = vi.spyOn(modelApi, "streamPrompt").mockImplementation(async (_body, onEvent, signal) => {
    handle.emit = onEvent;
    signal?.addEventListener("abort", () => { aborted = true; });
    onEvent({ kind: "lifecycle", text: "", event_type: "model_request_started", payload: {}, session_id: "other-session", response: null });
    await new Promise<void>((resolve) => { handle.finish = resolve; });
  });
  try {
    render(App);
    await signIn();
    await fireEvent.click(await screen.findByRole("button", { name: "Open Other conversation beside" }));
    const pane = await screen.findByRole("complementary", { name: "Pinned conversation" });
    await waitFor(() => expect(within(pane).getByLabelText("Prompt")).toBeInTheDocument());
    await fireEvent.input(within(pane).getByLabelText("Prompt"), { target: { value: "Keep going" } });
    await fireEvent.click(within(pane).getByRole("button", { name: "Send" }));
    await waitFor(() => expect(stream).toHaveBeenCalledTimes(1));

    await fireEvent.click(within(pane).getByRole("button", { name: "Close pinned conversation" }));
    await waitFor(() => expect(screen.queryByRole("complementary", { name: "Pinned conversation" })).toBeNull());

    // The turn was not stopped by closing its pane, and the main Chat is untouched.
    expect(aborted).toBe(false);
    expect(within(screen.getByRole("main")).queryByText("Keep going")).toBeNull();
    handle.emit({ ...workingFinal("Finished while closed."), session_id: "other-session", response: { ...(workingFinal("").response as object), session_id: "other-session", message: "Finished while closed." } as never });
    handle.finish();
    expect(within(screen.getByRole("main")).queryByText("Finished while closed.")).toBeNull();
  } finally { stream.mockRestore(); }
});

it("closing the pinned conversation leaves the main one as it was", async () => {
  runningChatSetup();
  render(App);
  await signIn();
  await fireEvent.click(await screen.findByRole("button", { name: "Open Current work beside" }));
  const pane = await screen.findByRole("complementary", { name: "Pinned conversation" });
  await fireEvent.click(within(pane).getByRole("button", { name: "Close pinned conversation" }));
  await waitFor(() => expect(screen.queryByRole("complementary", { name: "Pinned conversation" })).toBeNull());
  expect(screen.getAllByLabelText("Prompt")).toHaveLength(1);
});
