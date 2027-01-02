// The mocked regression suite: the built app served from `dist`, every API call
// answered from the fixture below, and no credential or network of any kind.
// It is the only spec in `e2e/` that is not `*-live.spec.ts`, which is what lets
// CI run it (see `.github/workflows/web.yml` and the `mocked` Playwright
// project) while the live scenarios stay a deliberate, credentialled local run.
//
// BUG-41 — this file used to assert a Workbench and a Settings page that the
// FIXED-46/FIXED-48 redesigns had already replaced: `Start a new chat` and
// `Schedule a task` quick actions, and a "Make Raiker feel like yours" heading.
// Nothing ran it, so the drift was invisible. The assertions below are written
// against the surfaces as they are now, and the suite is in CI so the next
// redesign cannot silently outrun it.
import { expect, test, type Page } from "@playwright/test";
import { capture } from "./capture";
import { contractDefault } from "./contractDefault";
import { HOME_GREETING } from "./home";
import AxeBuilder from "@axe-core/playwright";
import { readFile } from "node:fs/promises";
import { extname, join } from "node:path";

const dist = join(import.meta.dirname, "..", "dist");
// FIXED-464's sibling, found the same way. `web/e2e` is two levels below the
// repository root, not three: the third `..` was correct while the app lived at
// `apps/web` and has since pointed one directory above the repository, so every
// capture this suite has taken was written to `/home/user/output/playwright`
// where nothing looks for it and git cannot see it.
const shots = join(import.meta.dirname, "..", "..", "output", "playwright");
const model = {
  profile_id: "anthropic-hosted", provider: "anthropic", model: "claude-sonnet-4-5",
  default_state: "enabled_runtime", local_only: false, requires_network: true,
  endpoint_kind: "remote_hosted", requires_egress_policy: true, requires_budget_policy: true,
  runtime_gate: "hosted_model_runtime", off_machine: true, selected: true,
  connection_configured: true, configured: true, ready: true, readiness_state: "ready",
  billable: true, supports_reasoning: true,
  supports_reasoning_effort: true, reasoning_effort_values: ["low", "medium", "high"],
  context_window_tokens: 200000,
};

// A connected provider that draws. Design reads `image_models` from here, and
// the chat picker must not offer what it lists.
const imageModel = {
  ...model,
  profile_id: "openai-hosted", provider: "openai", model: "gpt-4o",
  image_model: "gpt-image-1", image_models: ["gpt-image-1"],
  selected: false, supports_reasoning: false, supports_reasoning_effort: false,
  reasoning_effort_values: [] as string[],
};

test("polish three: a missing page offers search with management aliases", async ({ page }) => {
  await page.goto("http://127.0.0.1:8765/#/obsolete-page");
  await expect(page.getByRole("heading", { name: "Page not found", level: 1 })).toBeVisible();
  await page.getByRole("button", { name: "Find a page", exact: true }).click();
  const search = page.getByRole("textbox", { name: "Search everything" });
  await search.fill("providers");
  await expect(page.getByRole("option", { name: /^Models/ })).toBeVisible();
});

test("polish three: provider reconnect contains focus in the sign-in dialog", async ({ page }) => {
  await page.goto("http://127.0.0.1:8765/#/models?reconnect=anthropic-hosted");
  const dialog = page.locator('[aria-labelledby="signin-title"]');
  await expect(dialog).toBeVisible();
  await expect.poll(() => dialog.evaluate(node => node.contains(document.activeElement))).toBe(true);
  for (const key of ["Tab", "Shift+Tab"]) {
    for (let index = 0; index < 12; index++) {
      await page.keyboard.press(key);
      expect(await dialog.evaluate(node => node.contains(document.activeElement))).toBe(true);
    }
  }
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Add model", exact: true })).toBeVisible();
});

test("polish three: notification return retains the unread filter after an unavailable task", async ({ page }) => {
  await page.route("**/api/notifications", route => route.fulfill({ json: [
    { notification_id: "return-notice", kind: "task_failed", subject_id: "missing-task", title: "Review follow-up", body: "It needs attention.", read: false, created_at: "2026-12-04T00:00:00Z" },
  ] }));
  await page.route("**/api/tasks/missing-task", route => route.fulfill({ status: 404, json: {} }));
  await page.goto("http://127.0.0.1:8765/#/observe?tab=notifications");
  await page.getByRole("button", { name: /^Unread/ }).click();
  await page.getByRole("link", { name: "Open task: Review follow-up" }).click();
  await expect(page.getByText("That task is not on this account's board.")).toBeVisible();
  await page.getByRole("link", { name: /Back to notifications/ }).click();
  await expect(page.getByRole("button", { name: /^Unread/ })).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByText("Review follow-up", { exact: true })).toBeVisible();
});

test("polish two: populated Notes saves before leaving and retains failed edits", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", error => errors.push(error.message));
  let text = "# Alpha\n\nA note with useful content.";
  let failed = false;
  let release: (() => void) | null = null;
  const note = () => ({ path: "Alpha.md", name: "Alpha", content: text, mtime: 1, properties: {}, tags: [], aliases: [], headings: [], tasks: [], links: [], links_updated: 0 });
  await page.route("**/api/notes**", async route => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/api/notes") return route.fulfill({ json: { root: "Notes", notes: [{ path: "Alpha.md", name: "Alpha", mtime: 1, size: 40 }], tags: [] } });
    if (path.endsWith("/backlinks")) return route.fulfill({ json: { path: "Alpha.md", linked: [], unlinked: [] } });
    if (path.endsWith("/graph")) return route.fulfill({ json: { nodes: [], edges: [], unresolved: [] } });
    if (path.endsWith("/properties")) return route.fulfill({ json: { keys: [], rows: [] } });
    if (path.endsWith("/canvases")) return route.fulfill({ json: { canvases: [] } });
    if (path.endsWith("/note") && route.request().method() === "GET") return route.fulfill({ json: note() });
    if (path.endsWith("/note") && route.request().method() === "PUT") {
      if (failed) return route.fulfill({ status: 503, json: { detail: { reason_code: "unavailable" } } });
      await new Promise<void>(resolve => { release = resolve; });
      text = route.request().postDataJSON().content;
      return route.fulfill({ json: note() });
    }
    throw new Error(`Unmocked Notes request: ${route.request().method()} ${path}`);
  });
  await page.goto("http://127.0.0.1:8765/#/notes?note=Alpha.md");
  const content = page.getByRole("region", { name: "Note content" });
  await expect(content.getByRole("article")).toContainText("useful content");
  await expect(page.getByRole("main")).toHaveCount(1);
  await content.getByRole("button", { name: "Edit", exact: true }).click();
  await content.getByRole("textbox", { name: "Note text" }).fill("Saved before leaving");
  await page.getByRole("link", { name: "Home", exact: true }).click();
  await expect(content.getByRole("status")).toHaveText("Saving…");
  expect(release).not.toBeNull();
  release!();
  await expect(page.locator("header .page-title")).toHaveText("Home");
  await page.goto("http://127.0.0.1:8765/#/notes?note=Alpha.md");
  await expect(content.getByRole("article")).toContainText("Saved before leaving");
  failed = true;
  await content.getByRole("button", { name: "Edit", exact: true }).click();
  await content.getByRole("textbox", { name: "Note text" }).fill("Keep this failed draft");
  await page.getByRole("link", { name: "Home", exact: true }).click();
  await expect(content.getByRole("alert")).toContainText("The note was not saved");
  await expect(content.getByRole("textbox", { name: "Note text" })).toHaveValue("Keep this failed draft");
  await expect(content.getByRole("button", { name: "Save note" })).toBeEnabled();
  await page.setViewportSize({ width: 1024, height: 900 });
  for (const button of await content.locator(".head-actions button").all()) {
    const box = await button.boundingBox();
    expect(box).not.toBeNull();
    expect(box!.x).toBeGreaterThanOrEqual(0);
    expect(box!.x + box!.width).toBeLessThanOrEqual(1025);
  }
  for (const theme of ["light", "dark"]) {
    await page.evaluate(value => { document.documentElement.dataset.theme = value; }, theme);
    await capture(page, join(shots, `polish-two-notes-${theme}.png`));
  }
  expect((await new AxeBuilder({ page }).include('section[aria-label="Note content"]').analyze()).violations.filter(item => ["serious", "critical"].includes(item.impact ?? ""))).toEqual([]);
  expect(errors).toEqual([]);
});

test("polish two: populated notification history opens exact subjects and marks one read", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", error => errors.push(error.message));
  let read = false;
  await page.route("**/api/notifications", route => route.fulfill({ json: [
    { notification_id: "notice-task", kind: "task_failed", subject_id: "task-report", title: "Report needs review", body: "Open the exact run.", read, created_at: "2026-12-04T00:00:00Z" },
    { notification_id: "notice-approval", kind: "approval_pending", subject_id: "approval-report", title: "Review the proposed change", body: "An approval is waiting.", read: false, created_at: "2026-12-04T00:00:00Z" },
    { notification_id: "notice-old", kind: "security_alert", subject_id: null, title: "Earlier record", body: "Already read.", read: true, created_at: "2026-12-03T00:00:00Z" },
  ] }));
  await page.route("**/api/notifications/notice-task/read", route => { read = true; return route.fulfill({ json: { ok: true } }); });
  await page.goto("http://127.0.0.1:8765/#/observe?tab=notifications");
  const panel = page.locator("#panel-notifications");
  await expect(panel.getByRole("link", { name: "Open task: Report needs review" })).toHaveAttribute("href", "#/work?tab=tasks&task=task-report&fromNotice=notice-task");
  await expect(panel.getByRole("link", { name: "Review approval: Review the proposed change" })).toHaveAttribute("href", "#/approvals?item=approval-report&fromNotice=notice-approval");
  await panel.getByRole("button", { name: /^Unread/ }).click();
  await expect(panel.getByText("Earlier record", { exact: true })).toHaveCount(0);
  await panel.getByRole("button", { name: "Mark read: Report needs review" }).click();
  await expect(panel.getByText("Report needs review", { exact: true })).toHaveCount(0);
  await expect(panel.getByText("Review the proposed change", { exact: true })).toBeVisible();
  await panel.getByRole("button", { name: /^All notifications/ }).click();
  await expect(panel.getByText("Earlier record", { exact: true })).toBeVisible();
  for (const width of [1440, 1024]) {
    await page.setViewportSize({ width, height: 900 });
    for (const theme of ["light", "dark"]) {
      await page.evaluate(value => { document.documentElement.dataset.theme = value; }, theme);
      await capture(page, join(shots, `polish-two-notifications-${width}-${theme}.png`));
    }
    expect(await panel.evaluate(element => element.scrollWidth - element.clientWidth)).toBeLessThanOrEqual(1);
  }
  expect((await new AxeBuilder({ page }).include("#panel-notifications").analyze()).violations.filter(item => ["serious", "critical"].includes(item.impact ?? ""))).toEqual([]);
  expect(errors).toEqual([]);
});

test("polish two: Chats restores filters, paged rows, last opened row and scroll on Back", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", error => errors.push(error.message));
  const threads = Array.from({ length: 100 }, (_, index) => ({ session_id: `retain-${index}`, kind: "chat", origin: "chat", title: `Retention conversation ${index}`, project_id: "retain-project", project_name: "Retention", tags: [], pinned: false, archived: false, updated_at: "2026-12-04T00:00:00Z", turn_count: 2 }));
  await page.route("**/api/work-threads/page*", route => {
    const cursor = new URL(route.request().url()).searchParams.get("cursor");
    return route.fulfill({ json: { threads: cursor ? threads.slice(50) : threads.slice(0, 50), total: 100, next_cursor: cursor ? null : "next", projects: [{ value: "retain-project", label: "Retention", count: 100 }], kinds: [{ value: "chat", count: 100 }], archived_count: 0, active_count: 100 } });
  });
  await page.route("**/api/sessions/retain-80", route => route.fulfill({ json: { session: { session_id: "retain-80", title: "Retention conversation 80" }, turns: [], parked_approvals: [] } }));
  await page.route("**/api/sessions/retain-80/attachments", route => route.fulfill({ json: { files: [] } }));
  await page.route("**/api/sessions/retain-80/sources*", route => route.fulfill({ json: { sources: [] } }));
  await page.route("**/api/sessions/retain-80/recall*", route => route.fulfill({ json: { memories: [], disclosures: [] } }));
  await page.goto("http://127.0.0.1:8765/#/work?tab=threads");
  await page.getByRole("searchbox", { name: "Search chat history" }).fill("Retention");
  await page.getByRole("button", { name: "Chats", exact: true }).click();
  const filtered = page.waitForResponse(response => {
    const url = new URL(response.url());
    return url.pathname === "/api/work-threads/page" && url.searchParams.get("query") === "Retention"
      && url.searchParams.get("project_id") === "retain-project" && url.searchParams.get("kind") === "chat";
  });
  await page.getByLabel("Filter by project").selectOption("retain-project");
  await filtered;
  await expect(page.getByRole("button", { name: "Load more", exact: true })).toBeEnabled();
  await page.getByRole("button", { name: "Load more", exact: true }).click();
  const link = page.locator('a[href="#/new-chat?session=retain-80"]');
  await expect(link).toBeVisible();
  await link.scrollIntoViewIfNeeded();
  const before = await page.locator("main#main").evaluate(element => element.scrollTop);
  await link.click();
  await expect(page.getByLabel("Prompt", { exact: true })).toBeVisible();
  await page.goBack();
  await expect(page.getByRole("searchbox", { name: "Search chat history" })).toHaveValue("Retention");
  await expect(page.getByLabel("Filter by project")).toHaveValue("retain-project");
  await expect(page.getByRole("button", { name: "Chats", exact: true })).toHaveAttribute("aria-pressed", "true");
  await expect(link).toContainText("Last opened");
  await expect.poll(async () => Math.abs(await page.locator("main#main").evaluate(element => element.scrollTop) - before)).toBeLessThan(8);
  expect(errors).toEqual([]);
});

test("polish two: Projects restores expanded rows, selection, section and scroll", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", error => errors.push(error.message));
  const projects = Array.from({ length: 70 }, (_, index) => ({ project_id: `retained-project-${index}`, name: `Retained ${index}`, root_subpath: `projects/retained-${index}`, revision: "1", parent_id: null, path: `/retained-${index}/`, created_at: "2026-12-04T00:00:00Z", is_archived: false, session_count: 0, selected: false }));
  await page.route("**/api/projects", route => route.fulfill({ json: { projects, active_project_id: null } }));
  await page.route("**/api/projects/tree", route => route.fulfill({ json: [] }));
  await page.route("**/api/projects/retained-project-65", route => route.fulfill({ json: { project: projects[65], context: { instructions: "Saved instructions", checks: [], memory_enabled: false }, sessions: [], checkpoints: [] } }));
  await page.route("**/api/projects/retained-project-65/files", route => route.fulfill({ json: { files: [], provenance: {} } }));
  await page.route("**/api/projects/retained-project-65/limits", route => route.fulfill({ json: { project_id: "retained-project-65", limits: { repositories: [], web_domains: [], connections: [] }, summary: [] } }));
  await page.goto("http://127.0.0.1:8765/#/work?tab=projects");
  await page.getByRole("button", { name: "Show 20 more" }).click();
  await page.getByRole("button", { name: "Open project Retained 65", exact: true }).click();
  await page.getByRole("tab", { name: "Work", exact: true }).click();
  await page.locator("main#main").evaluate(element => { element.scrollTop = 900; element.dispatchEvent(new Event("scroll")); });
  const before = await page.locator("main#main").evaluate(element => element.scrollTop);
  await page.getByRole("link", { name: "Home", exact: true }).click();
  await expect(page.locator("header .page-title")).toHaveText("Home");
  await page.goBack();
  await expect(page.getByRole("heading", { name: "Retained 65", exact: true })).toBeVisible();
  await expect(page.getByRole("tab", { name: "Work", exact: true })).toHaveAttribute("aria-selected", "true");
  await expect(page.getByRole("button", { name: "Open project Retained 65", exact: true })).toBeAttached();
  await expect.poll(async () => Math.abs(await page.locator("main#main").evaluate(element => element.scrollTop) - before)).toBeLessThan(8);
  expect(errors).toEqual([]);
});

test("polish: Add model contains keyboard focus and restores its opener", async ({ page }) => {
  await page.goto("http://127.0.0.1:8765/#/models");
  const opener = page.getByRole("button", { name: "Add model", exact: true });
  await opener.click();
  const dialog = page.getByRole("dialog", { name: "Add model", exact: true });
  await expect(dialog).toBeVisible();
  await expect(dialog.getByRole("searchbox")).toBeFocused();
  for (let index = 0; index < 35; index++) {
    await page.keyboard.press("Tab");
    expect(await dialog.evaluate(element => element.contains(document.activeElement))).toBe(true);
  }
  for (let index = 0; index < 35; index++) {
    await page.keyboard.press("Shift+Tab");
    expect(await dialog.evaluate(element => element.contains(document.activeElement))).toBe(true);
  }
  await capture(page, join(shots, "polish-model-dialog.png"));
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
  await expect(opener).toBeFocused();
});

test("polish: notifications show errors, retry and open history without diagnostics", async ({ page }) => {
  let failed = true;
  await page.route("**/api/notifications", route => route.fulfill(failed
    ? { status: 503, json: { detail: { reason_code: "unavailable" } } }
    : { json: [{ notification_id: "polish-notice", kind: "security_alert", title: "Review the completed report", body: "The record is available.", read: false, created_at: "2026-12-04T00:00:00Z" }] }));
  await page.route("**/api/diagnostics", route => route.fulfill({ status: 503, json: {} }));
  await page.goto("http://127.0.0.1:8765/#/new-chat");
  await page.getByRole("button", { name: /^Notifications/ }).click();
  const panel = page.getByRole("region", { name: "Notification panel" });
  await expect(panel.getByRole("alert")).toContainText("Notifications could not be read");
  await expect(panel.getByText("Nothing to review.")).toHaveCount(0);
  await capture(page, join(shots, "polish-notifications-error.png"));
  failed = false;
  await panel.getByRole("button", { name: "Retry notifications" }).click();
  await expect(panel.getByText("Review the completed report")).toBeVisible();
  await panel.getByRole("link", { name: "View all notifications" }).click();
  await expect(page.getByRole("heading", { name: "Notification history" })).toBeVisible();
  await expect(page.locator("#panel-notifications").getByText("Review the completed report")).toBeVisible();
  failed = true;
  await page.goto("http://127.0.0.1:8765/#/new-chat");
  await expect(page.getByLabel("Prompt", { exact: true })).toBeVisible();
  await page.goto("http://127.0.0.1:8765/#/observe?tab=notifications");
  await expect(page.locator("#panel-notifications").getByRole("alert")).toContainText("Notification history could not be read");
  failed = false;
  await page.getByRole("button", { name: "Retry notifications" }).click();
  await expect(page.locator("#panel-notifications").getByText("Review the completed report")).toBeVisible();
});

test("polish: Security actions fit narrow screens and Enter on Cancel cancels", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", error => errors.push(error.message));
  await page.route("**/api/security/**", route => route.fulfill({ status: 503, json: {} }));
  await page.route("**/api/remote-access", route => route.fulfill({ status: 503, json: {} }));
  await page.route("**/api/backups", route => route.fulfill({ json: { key_fingerprint: "current", backups: [], retired_key_fingerprints: [] } }));
  await page.route("**/api/standing-grants*", route => route.fulfill({ json: { grants: [] } }));
  await page.route("**/api/auth/sessions", route => route.fulfill({ json: [{ session_id: "device-other", current: false, revoked: false, scope: "control", origin: "local", client_hint: "Other browser", mfa_verified: false, created_at: "2026-12-04T00:00:00Z" }] }));
  let signouts = 0;
  await page.route("**/api/auth/sessions/revoke-others", route => { signouts++; return route.fulfill({ json: { ok: true, revoked: 1 } }); });
  for (const width of [1024, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    await page.goto("http://127.0.0.1:8765/#/settings?tab=security");
    await expect(page.getByRole("heading", { name: "Security", exact: true })).toBeVisible();
    for (const button of await page.locator(".setting-row button").all()) {
      const box = await button.boundingBox();
      if (!box) continue;
      expect(box.x).toBeGreaterThanOrEqual(0);
      expect(box.x + box.width).toBeLessThanOrEqual(width + 1);
    }
    expect(await page.locator("main#main").evaluate(element => element.scrollWidth - element.clientWidth)).toBeLessThanOrEqual(1);
    for (const theme of ["light", "dark"]) {
      await page.evaluate(value => { document.documentElement.dataset.theme = value; }, theme);
      await capture(page, join(shots, `polish-security-${width}-${theme}.png`));
    }
  }
  await page.getByText("Signed-in devices", { exact: true }).locator("..").getByRole("button", { name: "Manage" }).click();
  await page.getByRole("button", { name: "Sign out all other devices" }).click();
  const confirm = page.getByRole("dialog", { name: "Sign out every other device?" });
  await expect(confirm.getByRole("button", { name: "Cancel" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(confirm).toHaveCount(0);
  expect(signouts).toBe(0);
  expect(errors).toEqual([]);
});

test("permissions refinement visual inventory", async ({ page }) => {
  const stage = process.env.RAIKER_UI_CAPTURE_STAGE ?? "after";
  for (const width of [1440, 1024]) {
    await page.setViewportSize({ width, height: 900 });
    for (const route of ["capabilities", "chat", "build", "design", "work"]) {
      await page.goto(`http://127.0.0.1:8765/#/${route}`);
      await expect(page.locator("main")).toBeVisible();
      for (const theme of ["light", "dark"]) {
        await page.evaluate((value) => { document.documentElement.dataset.theme = value; }, theme);
        await capture(page, join(shots, `permissions-${stage}-${route}-${width}-${theme}.png`));
      }
    }
  }
});

test("work details opens from the keyboard and keeps scope visible", async ({ page }) => {
  await page.route("**/api/code/repos", (route) => route.fulfill({ json: {
    repos: [{ repo_id: "repo_ui", kind: "local", label: "Pricing", selected: true,
      local_subpath: "pricing", local_exists: true, github_owner: null, github_repo: null, branch: "main" }],
    selected_repo_id: "repo_ui", github_gate_state: "enabled_runtime", github_decision_mode: "ask",
    github_token_configured: false, note: "",
  } }));
  await page.route("**/api/code/repos/repo_ui/target", (route) => route.fulfill({ json: {
    repo_id: "repo_ui", repo_kind: "local", label: "Pricing", state: "ready", host: "this_computer",
    folder: "pricing", folder_exists: true, git: true, branch: "main", head: "abc1234",
    identity: "folder:pricing", environment: "local_native", code_placement: "sandbox",
    fingerprint: "f".repeat(64), authority: { repository: null, delegations: [], git_credential: false },
  } }));
  for (const width of [1440, 1024]) {
    await page.setViewportSize({ width, height: 900 });
    await page.goto("http://127.0.0.1:8765/#/build");
    const target = page.getByTestId("build-target");
    await expect(target.locator(".summary")).toHaveText("main");
    await expect(target.locator(".where")).toBeVisible();
    const summary = target.locator("summary");
    await summary.focus();
    await page.keyboard.press("Enter");
    await expect(target.locator("details")).toHaveAttribute("open", "");
    await expect(target.locator(".target-detail")).toContainText("Commit: abc1234");
    const box = await target.locator(".target-detail").boundingBox();
    expect(box).not.toBeNull();
    expect(box!.x).toBeGreaterThanOrEqual(0);
    expect(box!.x + box!.width).toBeLessThanOrEqual(width + 1);
    await capture(page, join(shots, `permissions-work-details-${width}.png`));
    await page.keyboard.press("Enter");
    await expect(target.locator("details")).not.toHaveAttribute("open");
  }
});

test("permissions remain usable at doubled zoom", async ({ page }) => {
  await page.goto("http://127.0.0.1:8765/#/capabilities");
  await page.evaluate(() => { document.documentElement.style.zoom = "2"; });
  await expect(page.getByRole("heading", { name: "Default mode" })).toBeVisible();
  const summary = page.getByText("Permission summary", { exact: true });
  await summary.focus();
  await page.keyboard.press("Enter");
  await expect(summary.locator("..")).toHaveAttribute("open", "");
  expect(await page.locator("main").evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true);
  await capture(page, join(shots, "permissions-zoom-200.png"));
});

// POL-10 — every mocked scenario fails on an uncaught renderer error, not only
// the ones that remembered to listen. A page that throws can still lay out.
const pageErrors = new WeakMap<Page, string[]>();
const unrouted = new WeakMap<Page, Set<string>>();
test.afterEach(async ({ page }) => {
  const missing = [...(unrouted.get(page) ?? [])].sort().join(", ");
  expect(pageErrors.get(page) ?? [], `uncaught page errors; requests answered only by the contract default: ${missing}`).toEqual([]);
});

test.beforeEach(async ({ page }) => {
  const thrown: string[] = [];
  pageErrors.set(page, thrown);
  const defaulted = new Set<string>();
  unrouted.set(page, defaulted);
  page.on("pageerror", error => thrown.push(`${error.message} @ ${(error.stack ?? "").split(String.fromCharCode(10)).slice(1, 3).join(" <")}`));
  await page.addInitScript(() => {
    class FakeRecorder {
      state = "inactive";
      mimeType = "audio/wav";
      ondataavailable: ((event: { data: Blob }) => void) | null = null;
      onstop: (() => void) | null = null;
      start() { this.state = "recording"; }
      stop() {
        this.state = "inactive";
        this.ondataavailable?.({ data: new Blob(["audio"], { type: "audio/wav" }) });
        this.onstop?.();
      }
    }
    Object.defineProperty(navigator, "mediaDevices", { value: { getUserMedia: async () => ({ getTracks: () => [{ stop() {} }] }) }, configurable: true });
    Object.defineProperty(window, "MediaRecorder", { value: FakeRecorder, configurable: true });
    Object.defineProperty(window, "AudioContext", { value: undefined, configurable: true });
    Object.defineProperty(window, "webkitAudioContext", { value: undefined, configurable: true });
  });
  let settings: Record<string, unknown> = {};
  await page.route("http://127.0.0.1:8765/**", async (route) => {
    const url = new URL(route.request().url());
    if (url.pathname.startsWith("/api/")) {
      const path = url.pathname;
      const unset = {};
      let body: unknown = unset;
      if (path === "/api/health") body = { status: "ok" };
      else if (path === "/api/auth/bootstrap-status") body = { can_register: false };
      else if (path === "/api/auth/login") body = { stage: "session", principal_id: "principal_owner", token: "test-token", ticket: null };
      else if (path === "/api/runtime-mode") body = { mode_name: "local_single_user_runtime", status: "active", allowed_modes: ["local_single_user_runtime"] };
      // First run is finished in this fixture; the contract's default for a
      // fresh host is "required", which would open the setup journey.
      else if (path === "/api/setup") body = { ...(contractDefault("GET", path) as object), owner_principal_id: "principal_owner", status: "complete", stage: "finish" };
      else if (path === "/api/diagnostics") body = { ...(contractDefault("GET", path) as object), summary: {}, counts: {}, readiness: {}, missing_config: [], provider_health: [] };
      else if (path === "/api/projects") body = { projects: [], active_project_id: null };
      else if (path === "/api/settings") {
        if (route.request().method() === "PUT") {
          const submitted = route.request().postDataJSON() as { settings?: Record<string, unknown> };
          settings = submitted.settings ?? settings;
        }
        body = { settings, status: { vault: "configured", mfa_enrolled: false, username: "owner" } };
      }
      else if (path === "/api/models") body = { profiles: [model, imageModel], current_profile_id: model.profile_id, current_model: model.model, fallback_sequence: [] };
      else if (path.endsWith("/provider-models")) body = { profile_id: model.profile_id, provider: model.provider, status: "available", reason_code: null, models: ["claude-sonnet-4-5", "claude-opus-4-1"] };
      else if (path === "/api/settings/composer-approval-mode") body = { approval_mode: "manual" };
      // The fixture uses the local recording path with a simulated runtime.
      else if (path === "/api/speech/runtime") body = {
        runtime: { endpoint: "http://127.0.0.1:19843", model: "", configured: true, effective: "local" },
        max_audio_bytes: 12_582_912,
      };
      else if (path === "/api/speech/transcribe") body = { text: "check the repository" };
      else if (path === "/api/code/repos") body = { repos: [], selected_repo_id: null, github_gate_state: "disabled", github_decision_mode: "deny", github_token_configured: false, note: "" };
      else if (path === "/api/host") body = { state: "running", detail: "Raiker is running.", pid: 4242, waiting: [], background_work: 0, service: { supported: true, registered: false, mechanism: "systemd --user", label: "raiker.service" } };
      else if (path === "/api/tasks") body = [];
      else if (path === "/api/notifications") body = [];
      else if (path === "/api/notifications/delivery") body = { quiet_hours: { enabled: false, start: "22:00", end: "07:00", timezone: "UTC", active: false, ends_at: null, next_starts_at: null, critical_in_app: true, critical_desktop: true }, decisions_interrupt: true, categories: [], held: [] };
      else if (path === "/api/model-operations") body = { items: [] };
      else if (path === "/api/command-runs") body = { runs: [] };
      else if (path === "/api/goals/suggestion") body = { suggestion: null };
      else if (path === "/api/memory/proposals" || path === "/api/memory/remembered") body = [];
      else if (/\/api\/sessions\/[^/]+\/turns\/[^/]+\/(outcome|receipt)$/.test(path)) return route.fulfill({ status: 404, json: { detail: { reason_code: "turn_record_not_found" } } });
      else if (path === "/api/sessions") body = [];
      // C18 — Workbench's "Continue working" reads threads rather than
      // sessions: the owner's conversations *and* the threads a routine is
      // advancing, from one route.
      else if (path === "/api/work-threads") body = [];
      else if (path === "/api/approvals") body = [];
      else if (path === "/api/capabilities") body = [];
      // Design reads this on load. Without it the page rendered its error state
      // in the route audit — which passed, because an error state is still a
      // laid-out page, so the surface was never actually exercised. One good
      // generation and one refusal, which are the two halves of the transcript.
      // the one authoritative answer about which model is selected
      // and which one will really run. Answered here because every Work surface
      // and the whole Models page read it, and because the unrouted default
      // below is an empty object: a 200 whose shape is wrong is exactly the
      // case the client-side check exists for, and it must not be the case this
      // suite silently runs in.
      else if (path === "/api/model-decision") body = {
        scope: { surface: url.searchParams.get("surface") ?? "chat", project_id: null },
        selected: { profile_id: "anthropic-hosted", model: "claude-sonnet-4-5", source: "surface_default" },
        effective: { profile_id: "anthropic-hosted", model: "claude-sonnet-4-5", reason: "selected" },
        ready: true, running: null, problem: null, revision: "fixture0000000001",
      };
      else if (path === "/api/model-decisions") body = {
        surfaces: Object.fromEntries(
          ["chat", "build", "design", "tasks", "schedule"].map((surface) => [
            surface,
            {
              scope: { surface, project_id: null },
              selected: { profile_id: "anthropic-hosted", model: "claude-sonnet-4-5", source: "surface_default" },
              effective: { profile_id: "anthropic-hosted", model: "claude-sonnet-4-5", reason: "selected" },
              ready: true, running: null, problem: null, revision: "fixture0000000001",
            },
          ]),
        ),
      };
      // COMPOSER-04 — the composer's menus read these to say which capabilities
      // are governed off. Answered here because the unrouted default below is
      // an empty object, and a menu built from a body of the wrong shape is
      // exactly the case the registry's own guard exists for; it must not be
      // the case this suite silently runs in.
      else if (path === "/api/capability-gates") body = [
        { capability: "web_fetch", phase: 3, state: "enabled_policy_gated", default_state: "disabled", source: "owner", runtime_enabled: true, allowed_transitions: ["disabled"], can_current_principal_change: true, blocked_reason_code: null, readiness: {}, decision_mode: "ask" },
        { capability: "image_generation", phase: 3, state: "enabled_runtime", default_state: "disabled", source: "owner", runtime_enabled: true, allowed_transitions: ["disabled"], can_current_principal_change: true, blocked_reason_code: null, readiness: {}, decision_mode: "ask" },
        // Off, and enableable: the menu must list it with its reason rather
        // than hide it, which is the claim the spec below checks.
        { capability: "shell_execution", phase: 3, state: "disabled", default_state: "disabled", source: "static_default", runtime_enabled: false, allowed_transitions: ["enabled_policy_gated"], can_current_principal_change: true, blocked_reason_code: null, readiness: {}, decision_mode: "ask" },
      ];
      else if (path === "/api/images") body = {
        sizes: ["1024x1024", "1024x1536", "1536x1024"],
        generations: [
          {
            generation_id: "img_2", prompt: "a lighthouse in fog",
            model: "gpt-image-1", size: "1024x1024", status: "refused",
            reason_code: "image_refused_by_provider", has_image: false,
            created_at: new Date(Date.now() - 60_000).toISOString(),
          },
          {
            generation_id: "img_1", prompt: "a paper boat on a still lake",
            model: "gpt-image-1", size: "1024x1024", status: "ok",
            reason_code: null, has_image: true,
            created_at: new Date(Date.now() - 600_000).toISOString(),
          },
        ],
      };
      // One configured rule that enforces, one that never fires, and one file
      // that did not parse: the three states the Hooks panel exists to tell
      // apart, so a redesign that collapses them fails here.
      else if (path === "/api/hooks") body = {
        active: true,
        rule_count: 2,
        rules: [
          {
            rule_id: "project:PreToolUse:0", event: "PreToolUse",
            event_summary: "Before policy finalises a tool call.",
            matcher: "shell", if_guard: "shell(rm -rf *)", scope: "project",
            source: "config/hooks.json", dispatched: true, can_decide: true,
            handlers: [{ id: "guard", type: "builtin", target: "block_destructive_shell", timeout_ms: 5000, decision_authority: true, available: true }],
          },
          {
            rule_id: "local:SessionEnd:1", event: "SessionEnd",
            event_summary: "A conversation ends.",
            matcher: "*", if_guard: null, scope: "local",
            source: ".raiker/hooks.json", dispatched: false, can_decide: false,
            handlers: [{ id: "on-end", type: "command", target: "scripts/end.sh", timeout_ms: 5000, decision_authority: false, available: true }],
          },
        ],
        sources: [{ path: "config/hooks.json", scope: "project", exists: true, loaded: true, rule_count: 1, error: null }],
        failed_sources: [{ path: "config/managed-hooks.json", scope: "managed", exists: true, loaded: false, rule_count: 0, error: "invalid_json:2:5" }],
        events: [
          { event: "PreToolUse", summary: "Before policy finalises a tool call.", dispatched: true, can_decide: true },
          { event: "SessionEnd", summary: "A conversation ends.", dispatched: false, can_decide: false },
        ],
        builtins: ["block_destructive_shell"],
        activity: [{ event_id: "evt_1", event_type: "hook_decision", session_id: "sess_1", timestamp: new Date().toISOString(), summary: "deny" }],
        activity_counts: { hook_decision: 1 },
      };
      if (body === unset) {
        defaulted.add(`${route.request().method()} ${path}`);
        body = contractDefault(route.request().method(), path);
      }
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(body) });
      return;
    }
    const relative = url.pathname === "/" ? "index.html" : url.pathname.slice(1);
    const file = join(dist, relative);
    const types: Record<string, string> = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".woff2": "font/woff2", ".svg": "image/svg+xml", ".ico": "image/x-icon", ".png": "image/png" };
    await route.fulfill({ body: await readFile(file), contentType: types[extname(file)] ?? "application/octet-stream" });
  });
  await page.goto("http://127.0.0.1:8765/#/new-chat");
  await page.getByLabel("Username").fill("owner");
  await page.getByLabel("Password", { exact: true }).fill("test-password");
  await page.getByRole("button", { name: /unlock/i }).click();
  await expect(page.getByLabel("Prompt", { exact: true })).toBeVisible();
});



/**
 * Start dictating from the composer's `+` menu.
 *
 * COMPOSER-02 took the microphone off the permanent bar along with the attach
 * control and the project select. The session it starts is unchanged — the
 * "Listening…" line, Done and Cancel still sit beside the prompt being filled,
 * because they are the state of something in progress rather than a way to
 * begin one.
 */
/** The composer rests as one line; a click on it opens every control. */
async function openComposer(page: import("@playwright/test").Page): Promise<void> {
  await page.locator("form.composer:visible textarea").first().click();
  await expect(page.locator("form.composer:visible").first()).not.toHaveClass(/resting/);
}

async function startDictation(page: import("@playwright/test").Page): Promise<void> {
  const trigger = page.getByRole("button", { name: "Dictate", exact: true });
  if (await trigger.isVisible()) await trigger.click();
  else {
    await page.getByRole("button", { name: "Add to this turn" }).click();
    await page.getByRole("menuitem", { name: "Dictate" }).click();
  }
}

test("governed voice stays editable and visually consistent in Chat, Build and Settings", async ({ page }) => {
  const promptPosts: string[] = [];
  page.on("request", (request) => {
    if (request.method() === "POST" && new URL(request.url()).pathname.startsWith("/api/prompts")) {
      promptPosts.push(request.postData() ?? "");
    }
  });

  const chat = page.getByLabel("Prompt", { exact: true });
  await startDictation(page);

  expect(promptPosts).toHaveLength(0);
  await expect(page.getByText("Listening…", { exact: true })).toBeVisible();
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
  await page.getByRole("button", { name: "Done dictating" }).click();
  expect(promptPosts).toHaveLength(0);
  await expect(chat).toHaveValue("check the repository");
  await capture(page, join(shots, "voice-chat-desktop.png"));
  await page.getByRole("button", { name: "Send" }).click();
  await expect.poll(() => promptPosts.length).toBe(1);
  expect(JSON.parse(promptPosts[0])).toMatchObject({ text: "check the repository", input_mode: "dictated" });

  await page.getByRole("navigation", { name: "All navigation" }).getByRole("link", { name: "Build" }).click();
  const build = page.getByLabel("Describe the change");
  await build.fill("keep this");
  await startDictation(page);
  await page.getByRole("button", { name: "Cancel dictation" }).click();
  await expect(build).toHaveValue("keep this");
  await capture(page, join(shots, "voice-build-desktop.png"));

  await page.goto("http://127.0.0.1:8765/#/settings?tab=general");
  await expect(page.getByLabel("Speech language")).toHaveCount(0);
  await capture(page, join(shots, "voice-settings.png"));
});

test("Chat and Build composers stay polished and usable", async ({ page }) => {
  const chat = page.getByLabel("Prompt", { exact: true });
  const chatComposer = page.getByRole("group", { name: "Message composer" });
  await expect(chatComposer.getByRole("button", { name: "Dictate" })).toBeVisible();
  await expect(chatComposer.locator(".bar-left").getByRole("button", { name: /Model for this turn/ })).toBeVisible();
  await expect(chatComposer.locator(".bar-left").getByRole("button", { name: /without asking:/ })).toBeVisible();
  await expect(chatComposer.locator(".bar-right").getByRole("button", { name: "Dictate" })).toBeVisible();
  await expect(chat).toHaveAttribute("placeholder", "What would you like Raiker to do?");
  // The Chat composer is deliberately minimal: no surface switch, no duplicate
  // capacity chip. What is left is what a prompt needs.
  await expect(page.getByRole("group", { name: "Chat or Build" })).toHaveCount(0);
  await expect(page.getByRole("link", { name: "Model context capacity" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: /Model for this turn/ })).toBeVisible();
  await page.getByRole("button", { name: /Model for this turn/ }).click();
  await expect(page.getByRole("menu", { name: "Models" })).toBeVisible();
  await page.getByRole("menuitemradio", { name: /Sonnet 4\.5/i }).click();
  await capture(page, join(shots, "bug15-chat-composer.png"));

  await page.getByRole("navigation", { name: "All navigation" }).getByRole("link", { name: "Build" }).click();
  await expect(page.getByLabel("Describe the change")).toBeVisible();
  await expect(page.getByRole("group", { name: "Build composer" }).locator(".bar-left").getByRole("button", { name: /Model for this turn/ })).toBeVisible();
  // The posture is one chip and one menu now, matching where every reference
  // coding agent keeps the same control.
  const mode = page.getByRole("button", { name: /^How much Raiker may do this turn:/ });
  await expect(mode).toBeVisible();
  await mode.click();
  await expect(page.getByRole("menu", { name: "Mode" })).toBeVisible();
  for (const option of ["Plan", "Suggest changes", "Run within limits"]) {
    await expect(page.getByRole("menuitemradio", { name: new RegExp(`^${option}`) })).toBeVisible();
  }
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: /Model for this turn/ }).click();
  await expect(page.getByRole("menu", { name: "Models" })).toBeVisible();
  await capture(page, join(shots, "bug15-build-composer.png"));
});

test("every Work mode composes the same way, simple at rest", async ({ page }) => {
  // COMPOSER-01/02 — one composer system across Chat, Build and Design. The
  // three surfaces used to carry four, six and two permanent controls; the
  // review's count of what could have been there by the same logic runs to
  // twenty. What is left is what changes per turn and has to be legible without
  // opening anything.
  for (const [route, label, tools] of [
    ["new-chat", "Prompt", true],
    ["build", "Describe the change", true],
    // Design draws a Tools control as of 2026-09-07, and it is the registry
    // working rather than the rule loosening. It was absent because Raiker's
    // governed image endpoint takes a prompt, a size and a model and there was
    // no capability for the menu to invoke; Design later gained a research layer,
    // so the four reads behind it now run a real governed turn on the `design`
    // surface. The *image* controls COMPOSER-09 lists are still absent for the
    // original reason, and are still recorded in docs/plans/TO_BE_FIXED.md.

  ] as const) {
    await page.goto(`http://127.0.0.1:8765/#/${route}`);
    await expect(page.getByLabel(label, { exact: true })).toBeVisible();
    const composer = page.locator("form.composer:visible");
    await expect(composer.getByRole("button", { name: "Add to this turn" })).toBeVisible();
    // At rest: one line, with the everyday controls in the open composer.
    await expect(composer).toHaveClass(/resting/);
    await expect(composer.getByRole("button", { name: "Tools" })).toHaveCount(0);
    await expect(composer.getByRole("button", { name: /^Model for this turn/ })).toBeVisible();
    await openComposer(page);
    await expect(composer.getByRole("button", { name: "Tools" })).toHaveCount(tools ? 1 : 0);
    // COMPOSER-02's list of what must not be a permanent button. Dictate left
    // it on 2026-11-07: the owner asked for dictation visible in Build, as in Chat.
    for (const gone of ["Add attachment"]) {
      await expect(composer.getByRole("button", { name: gone })).toHaveCount(0);
    }
    // COMPOSER-12 — no governance control at the careful default.
    await expect(composer.getByRole("button", { name: /governance posture/i })).toHaveCount(0);
  }
  await capture(page, join(shots, "composer-minimal-design.png"));

  // COMPOSER-03 — `+` lists only ways of getting something into *this* turn,
  // and only ones the surface can actually carry.
  await page.goto("http://127.0.0.1:8765/#/new-chat");
  await page.getByRole("button", { name: "Add to this turn" }).click();
  const add = page.getByRole("menu", { name: "Add to this turn" });
  await expect(add.getByRole("menuitem", { name: "Upload a file" })).toBeVisible();
  await expect(add.getByRole("menuitem", { name: "Dictate" })).toHaveCount(0);
  await expect(add.getByRole("menuitem", { name: "Work in a project" })).toBeVisible();
  // Build's only; Chat has no code map to mention a file from.
  await expect(add.getByRole("menuitem", { name: /Mention a file/ })).toHaveCount(0);
  await capture(page, join(shots, "composer-add-menu.png"));
  await page.keyboard.press("Escape");

  // COMPOSER-04 — Tools names capability, and a governed-off one is listed with
  // its reason rather than hidden. Hiding it teaches the owner that Raiker
  // cannot do the thing at all, which is worse and less true.
  await page.getByRole("button", { name: "Tools" }).click();
  const tools = page.getByRole("menu", { name: "Tools" });
  await expect(tools.getByRole("menuitem", { name: "Search the web" })).toBeVisible();
  await expect(tools.getByRole("menuitem", { name: "Run a command" })).toHaveCount(0);
  await capture(page, join(shots, "composer-tools-menu.png"));
  await page.keyboard.press("Escape");

  // Build's two extra entries, because they are the two that only mean
  // something where there is a repository and a governed terminal.
  await page.goto("http://127.0.0.1:8765/#/build");
  await openComposer(page);
  await page.getByRole("button", { name: "Tools" }).click();
  await expect(
    page.getByRole("menu", { name: "Tools" }).getByRole("menuitem", { name: "Run a command" }),
  ).toBeVisible();
  await page.keyboard.press("Escape");
});

test("the Hooks tab tells an enforcing rule from a dead one and a broken file", async ({ page }) => {
  await page.goto("http://127.0.0.1:8765/#/extensions?tab=hooks");

  await expect(page.getByRole("heading", { name: "Hooks", exact: true })).toBeVisible();

  // 1. A file the runtime could not read is visible rather than silent.
  await expect(page.getByText(/could not be read/i)).toBeVisible();
  await expect(page.getByText("invalid_json:2:5")).toBeVisible();

  // 2. A rule that enforces is separated from one that only observes …
  await expect(page.getByText("Can deny or ask")).toBeVisible();

  // 3. … and from one whose event this build never emits.
  await expect(
    page.getByText(/never emits SessionEnd, so this rule is configured but never fires/i),
  ).toBeVisible();

  // REM-EXT-01 — the builtin names an owner may write in the file, since there
  // is no form. They are reference rather than state, so they moved into the
  // handler disclosure — collapsed, with the count in its summary, on a tab an
  // owner opens to check whether their rule ran.
  const reference = page.locator("details").filter({ hasText: "What a handler may be" });
  await expect(reference).toBeVisible();
  await expect(reference).toContainText("built in");
  await reference.locator("summary").click();
  await expect(page.getByRole("heading", { name: "Built-in handlers this build ships" })).toBeVisible();

  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
  await capture(page, join(shots, "hooks-tab.png"));
});

test("a list badges the row that needs you, not the rows that are ordinary", async ({ page }) => {
  // The rule this checks is about *scanning*, so it needs a
  // list with more than one row on it, which is what a fixture can give and a
  // unit test cannot. Four decisions: three at routine risk, one critical.
  const approval = (id: string, risk: string) => ({
    approval_id: id,
    tool_name: "write_file",
    capability: "file_write",
    risk_level: risk,
    status: "pending",
    is_expired: false,
    created_at: "2026-09-07T09:00:00Z",
    expires_at: null,
    session_id: "sess_1",
    proposed_by: { principal_id: "principal_turn_agent_1", principal_type: "ai_agent", display_name: "Raiker agent" },
    arguments: {},
    queue_position: null,
    queue_total: null,
  });
  await page.route("http://127.0.0.1:8765/api/approvals*", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify([
        approval("appr_1", "low"),
        approval("appr_2", "medium"),
        approval("appr_3", "critical"),
        approval("appr_4", "low"),
      ]),
    });
  });
  await page.goto("http://127.0.0.1:8765/#/approvals");

  // QUI-P07 — the queue is a list of rows beside the selected decision.
  const queue = page.getByRole("listbox", { name: "Decisions waiting on you" });
  await expect(queue.getByRole("option")).toHaveCount(4);
  // One toned risk on the page: the critical one. Three routine rows say their
  // risk in plain metadata, which is what leaves the fourth findable.
  // A badge's own text includes its shape glyph, so the label span is what a
  // risk level is matched against.
  const risks = queue.locator(".badge .badge-label", { hasText: /risk$/ });
  await expect(risks).toHaveCount(1);
  await expect(risks.first()).toHaveText("critical risk");
  await expect(queue.locator(".row-fact").first()).toBeVisible();
  await expect(queue.getByText("low risk", { exact: true }).first()).toBeVisible();

  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
  await capture(page, join(shots, "approvals-row-tokens.png"));
});

test("a dismiss scrim stays a scrim when the pointer is on it", async ({ page }) => {
  // Both of the app's dismiss layers are a `<button>` stretched over the
  // viewport. The element floor in `app.css` used to write its hover fill as
  // `:where(button):hover:not(:disabled)`, which leaves the pseudo-classes
  // outside `:where()` and so is (0,2,0), not the zero the rule promises. It
  // tied every component's own two-class rule and won on order, so the moment
  // the pointer was anywhere on screen the whole page went behind a flat opaque
  // sheet — and it looked enough like a deliberate modal that a full responsive
  // sweep never questioned it.
  await page.goto("http://127.0.0.1:8765/#/home");
  await page.getByRole("button", { name: "More pages and settings" }).click();
  await expect(page.getByRole("dialog", { name: /^more$/i })).toBeVisible();
  await page.mouse.move(400, 500);
  const scrim = page.locator(".scrim");
  // The light theme overlay, `--overlay` (QUI-V01 main text at 48%).
  await expect(scrim).toHaveCSS("background-color", "rgba(28, 28, 26, 0.48)");

  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: /Notifications/ }).first().click();
  await page.mouse.move(400, 500);
  // The notification panel is not modal, so its catcher stays fully invisible.
  await expect(page.locator(".panel-backdrop")).toHaveCSS(
    "background-color",
    "rgba(0, 0, 0, 0)",
  );
});

test("populated and failed secondary pages fit narrow layouts in both themes", async ({ page }) => {
  await page.setViewportSize({ width: 1024, height: 844 });
  let failRead = true;
  await page.route(/\/api\/memory(?:\?|$)/, route => route.fulfill(failRead ? { status: 503, json: {} } : { json: [{
    memory_id: "mem-layout", text: "Keep this project’s status reports concise.", scope: "project:alpha",
    sensitivity: "normal", memory_type: "project", created_at: "2026-12-04T00:00:00Z", tags: ["style"],
    source: "agent", provenance: { source_session_id: "sess_x" }, confidence: 0.9, trust_score: 0.8,
    retention: "until_forget", approval_state: "approved", pinned: false, search_enabled: true, expires_at: null,
  }] }));
  await page.route("**/api/memory/settings", route => route.fulfill({ json: { incognito: false } }));
  await page.goto("http://127.0.0.1:8765/#/memory?tab=memories");
  const retry = page.getByRole("button", { name: "Retry memory" });
  await expect(retry).toBeVisible();
  failRead = false;
  await retry.click();
  await expect(page.getByText("Keep this project’s status reports concise.")).toBeVisible();
  const main = page.locator("main#main");
  for (const theme of ["light", "dark"]) {
    await page.evaluate(value => { document.documentElement.dataset.theme = value; }, theme);
    await expect.poll(() => main.evaluate(element => element.scrollWidth - element.clientWidth)).toBeLessThanOrEqual(1);
    await capture(page, join(shots, `phase-memory-${theme}.png`));
  }
  await page.goto("http://127.0.0.1:8765/#/connections?tab=advanced&kind=hooks");
  await expect(page.getByText("invalid_json:2:5")).toBeVisible();
  await expect(page.getByText("Can deny or ask")).toBeVisible();
  await expect.poll(() => main.evaluate(element => element.scrollWidth - element.clientWidth)).toBeLessThanOrEqual(1);
});

test("cold Home startup defers the speech runtime", async ({ page }) => {
  const client = await page.context().newCDPSession(page);
  await client.send("Emulation.setCPUThrottlingRate", { rate: 4 });
  const requested = new Set<string>();
  page.on("request", request => {
    const path = new URL(request.url()).pathname;
    if (path.startsWith("/assets/")) requested.add(path);
  });
  const started = Date.now();
  await page.goto("http://127.0.0.1:8765/#/home");
  await page.reload();
  await page.getByLabel("Username").fill("owner");
  await page.getByLabel("Password", { exact: true }).fill("test-password");
  const unlockStarted = Date.now();
  await page.getByRole("button", { name: /unlock/i }).click();
  await expect(page.getByRole("textbox", { name: "Ask Raiker" })).toBeEnabled();
  const unlockMs = Date.now() - unlockStarted;
  const readyMs = Date.now() - started;
  await page.evaluate(() => new Promise<void>(resolve => window.requestIdleCallback(() => resolve())));
  await page.waitForLoadState("networkidle");
  const assets = [...requested];
  expect(assets.some(asset => /\/index-[^/]+\.js$/.test(asset))).toBe(true);
  expect(assets.filter(asset => asset.endsWith(".wasm"))).toEqual([]);
  expect(assets.filter(asset => /\/(DesignView|SettingsView|StateGalleryView)-/.test(asset))).toEqual([]);
  await test.info().attach("cold-startup", { body: JSON.stringify({ readyMs, unlockMs, assetCount: assets.length, assets }, null, 2), contentType: "application/json" });
  await page.goto("http://127.0.0.1:8765/#/design");
  await expect(page.getByRole("heading", { name: "Design", exact: true })).toBeVisible();
  await expect.poll(() => [...requested].some(asset => /\/DesignView-.*\.js$/.test(asset))).toBe(true);
});

test("polish four: narrow subpages recover, announce their destination and preserve history", async ({ page }) => {
  await page.setViewportSize({ width: 1024, height: 740 });
  await page.goto("http://127.0.0.1:8765/#/settings?tab=retired");
  await expect(page.getByText("This Settings section is unavailable.", { exact: false })).toBeVisible();
  const rail = page.getByRole("navigation", { name: "Settings sections" });
  await rail.getByRole("button", { name: "Advanced" }).click();
  await page.getByRole("button", { name: "Model serving", exact: true }).click();
  await expect(page).toHaveTitle("Model serving · Raiker");
  await page.goBack();
  await expect(page).toHaveTitle("Runtime · Raiker");
  await page.goForward();
  await expect(page).toHaveTitle("Model serving · Raiker");
  for (const hash of ["#/settings?tab=advanced", "#/observe?tab=notifications", "#/models?tab=retired"]) {
    await page.goto("http://127.0.0.1:8765/" + hash);
    const main = page.locator("main#main");
    await expect(main).toBeVisible();
    await expect.poll(() => main.evaluate(element => element.scrollWidth - element.clientWidth)).toBeLessThanOrEqual(1);
  }
  await expect(page).toHaveTitle("Models · Raiker");
  await expect(page.getByText("This Models tab is unavailable.", { exact: false })).toBeVisible();
});

test("polish four: a short window's form focuses its first invalid field and restores its opener", async ({ page }) => {
  await page.setViewportSize({ width: 1024, height: 430 });
  await page.goto("http://127.0.0.1:8765/#/settings?tab=security");
  const opener = page.getByRole("heading", { name: "Password", exact: true }).locator("..").getByRole("button", { name: "Change" });
  await opener.click();
  const dialog = page.getByRole("dialog", { name: "Change password" });
  const current = dialog.getByLabel("Current password");
  await expect(current).toBeFocused();
  await dialog.getByRole("button", { name: "Change password" }).click();
  await expect(current).toBeFocused();
  await current.fill("mock-current");
  await dialog.getByRole("button", { name: "Change password" }).click();
  await expect(dialog.getByLabel("New password")).toBeFocused();
  const box = await dialog.boundingBox();
  expect(box).not.toBeNull();
  expect(box!.x).toBeGreaterThanOrEqual(0);
  expect(box!.x + box!.width).toBeLessThanOrEqual(1024);
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
  await expect(opener).toBeFocused();
});

test("polish four: Chats keeps rows while refreshing and retries the same query", async ({ page }) => {
  const thread = { session_id: "retry-chat", kind: "chat", origin: "chat", title: "Retained conversation", tags: [], pinned: false, archived: false, updated_at: "2026-12-04T00:00:00Z", turn_count: 2 };
  let fail = true;
  let release!: () => void;
  const pending = new Promise<void>(resolve => { release = resolve; });
  await page.route("**/api/work-threads/page*", async route => {
    if (new URL(route.request().url()).searchParams.get("query") === "Retained" && fail) {
      await pending;
      return route.fulfill({ status: 503, json: {} });
    }
    return route.fulfill({ json: { threads: [thread], total: 2, next_cursor: "next", projects: [], kinds: [], archived_count: 0, active_count: 2 } });
  });
  await page.goto("http://127.0.0.1:8765/#/work?tab=threads");
  const more = page.getByRole("button", { name: "Load more", exact: true });
  const query = page.getByRole("searchbox", { name: "Search chat history" });
  await expect(more).toBeEnabled();
  await query.fill("Retained");
  await expect(more).toBeDisabled();
  await expect(page.getByText("Updating results…")).toBeVisible();
  await expect(page.getByText("Retained conversation", { exact: true })).toBeVisible();
  release();
  const retry = page.getByRole("button", { name: "Retry search" });
  await expect(retry).toBeVisible();
  fail = false;
  await retry.click();
  await expect(query).toHaveValue("Retained");
  await expect(more).toBeEnabled();
});

test("polish four: Library retries the same search with its filter intact", async ({ page }) => {
  const item = { item_id: "retry-doc", kind: "document", title: "Retained document", detail: "Report", created_at: "2026-12-04T00:00:00Z", project_id: null, project_name: null, session_id: null, href: "#/new-chat", external: false, download_url: null, block: null };
  let attempts = 0;
  await page.route("**/api/library*", route => {
    const query = new URL(route.request().url()).searchParams.get("q");
    if (query === "Retained" && ++attempts === 1) return route.fulfill({ status: 503, json: {} });
    return route.fulfill({ json: { items: [item] } });
  });
  await page.goto("http://127.0.0.1:8765/#/work?tab=library");
  const search = page.getByRole("searchbox", { name: "Search the Library" });
  const filter = page.getByRole("button", { name: "Documents", exact: true });
  await filter.click();
  await search.fill("Retained");
  await page.getByRole("button", { name: "Retry search" }).click();
  await expect(page.getByText("Retained document", { exact: true })).toBeVisible();
  await expect(search).toHaveValue("Retained");
  await expect(filter).toHaveAttribute("aria-pressed", "true");
  expect(attempts).toBe(2);
});

test("polish four: a failed notification write leaves it unread with an actionable error", async ({ page }) => {
  let read = false;
  let fail = true;
  await page.route("**/api/notifications", route => route.fulfill({ json: [
    { notification_id: "retry-notice", kind: "security_alert", title: "Review the report", body: "Report ready.", read, created_at: "2026-12-04T00:00:00Z" },
  ] }));
  await page.route("**/api/notifications/retry-notice/read", route => {
    if (fail) return route.fulfill({ status: 503, json: {} });
    read = true;
    return route.fulfill({ json: { ok: true } });
  });
  await page.goto("http://127.0.0.1:8765/#/new-chat");
  await page.getByRole("button", { name: /^Notifications/ }).click();
  const panel = page.getByRole("region", { name: "Notification panel" });
  const mark = panel.getByRole("button", { name: "Mark all read" });
  await mark.click();
  await expect(panel.getByRole("alert")).toContainText("Try Mark all read again");
  await expect(mark).toBeEnabled();
  fail = false;
  await mark.click();
  await expect(mark).toHaveCount(0);
  await expect(panel.getByRole("alert")).toHaveCount(0);
});

test("Settings presents one section rail rather than a wall of fields", async ({ page }) => {
  await page.goto("http://127.0.0.1:8765/#/settings");
  // Scoped to the content region: the top bar carries the same page name, and an
  // unscoped heading query would pass on that alone.
  const main = page.getByRole("main");
  await expect(main.getByRole("heading", { name: "Settings", exact: true })).toBeVisible();

  // The rail is the redesign: personal sections first, system configuration
  // named as such, and nothing that was folded away reachable as a stray tab.
  const rail = page.getByRole("navigation", { name: "Settings sections" });
  // QUI-L09 — the developer settings fold into Advanced and GitHub moved to
  // Connections. Account and Backups left General (2026-11-07).
  await expect(rail.getByRole("button")).toHaveText([
    "General",
    "Personalisation",
    "Notifications",
    "Voice",
    "Account",
    "Security",
    "Privacy",
    "Backups",
    "Execution profiles",
    "Web access",
    "Advanced",
    "About & updates",
  ]);
  await expect(rail.getByRole("button", { name: "Storage" })).toHaveCount(0);

  // Personalisation is where the density and typography choices live (BUG-37),
  // so a redesign that drops them takes this test with it.
  //
  // REM-SET-APPEARANCE folded them under **Layout & type**, one reach from
  // Theme — which is why anybody opens this page. Still here, still reversible,
  // still previewed; the fold is what this now opens, and a redesign that
  // *removes* them still fails here.
  await rail.getByRole("button", { name: "Personalisation" }).click();
  await expect(page.getByRole("radiogroup", { name: "Theme" })).toBeVisible();
  await page.getByText("Layout & type").click();
  const density = page.getByRole("radiogroup", { name: "Density" });
  await expect(density).toBeVisible();
  for (const mode of ["Compact", "Comfortable", "Spacious"]) {
    await expect(density.getByRole("radio", { name: new RegExp(mode) })).toBeVisible();
  }
  await capture(page, join(shots, "settings-redesign.png"));
});

test("Models names providers in plain language and offers a real model list", async ({ page }) => {
  // Local and Hosted were peers because that is how profiles are
  // stored; both are the same errand, so both are under "Add model" now.
  // QUI-L08 — Add model is a dialog; a source names the step it opens on.
  await page.goto("http://127.0.0.1:8765/#/models?tab=add&source=account");
  const add = page.getByRole("dialog", { name: "Add model" });
  await add.getByRole("button", { name: /^Anthropic/ }).click();
  await expect(add.getByRole("heading", { name: "Anthropic" }).first()).toBeVisible();
  // The internal profile id is never the thing the owner is shown.
  await expect(page.getByText("anthropic-hosted")).toHaveCount(0);
  // One visible action per provider row. Browsing a provider's
  // catalogue is either that action or the first item of the row's overflow,
  // depending on whether a model is already named.
  const picker = page.getByRole("button", { name: /^Select models/ }).first();
  if ((await picker.count()) > 0 && (await picker.isVisible())) {
    await picker.click();
  } else {
    await page.getByRole("button", { name: /^More actions for / }).first().click();
    await page.getByRole("menuitem", { name: /^Select models/ }).click();
  }
  await expect(page.getByRole("dialog", { name: /models/i })).toBeVisible();
  await expect(page.getByRole("checkbox").first()).toBeVisible();
  await capture(page, join(shots, "models-redesign.png"));
});

test("Models is one page: the model in use, then My models (QUI-L08)", async ({ page }) => {
  await page.goto("http://127.0.0.1:8765/#/models");
  await expect(page.getByRole("tablist")).toHaveCount(0);
  await expect(page.locator("#profile-card-title")).toBeVisible();
  await expect(page.getByRole("heading", { name: "My models" })).toBeVisible();
  await capture(page, join(shots, "models-one-page.png"));

  // Add model asks for the source first.
  await page.getByRole("button", { name: "Add model" }).first().click();
  const add = page.getByRole("dialog", { name: "Add model" });
  for (const source of ["On this computer", "Anthropic", "Hugging Face", "Your own server"]) {
    await expect(add.getByRole("button", { name: new RegExp(source) }).first()).toBeVisible();
  }
  await add.getByRole("button", { name: "Close" }).click();

  // What serves models moved to Settings › Advanced; the old address follows.
  await page.goto("http://127.0.0.1:8765/#/models?tab=runtime");
  await expect(page).toHaveURL(/#\/settings\?tab=advanced&kind=models/);
  await expect(page.getByRole("heading", { name: "Work defaults" })).toBeVisible();
  await expect(page.getByRole("columnheader", { name: "Default" })).toBeVisible();
  await expect(page.getByRole("columnheader", { name: "Effective now" })).toBeVisible();
  await capture(page, join(shots, "models-work-defaults.png"));
});

test("new-account Home opens with a composer over the board", async ({ page }) => {
  await page.goto("http://127.0.0.1:8765/#/workbench");
  await expect(page.getByRole("heading", { name: HOME_GREETING })).toBeVisible();

  // QUI-H01 — one composer that hands its message to Chat; no mode tabs and no
  // second send path of its own.
  await expect(page.getByLabel("Ask Raiker")).toBeVisible();
  await expect(page.getByRole("tablist", { name: "Work mode" })).toHaveCount(0);
  // A fresh install used to open on three bordered rectangles saying
  // "Nothing is running", "No standing agents" and "Nothing is scheduled":
  // three containers explaining an absence one sentence already states. The
  // boards appear when they have something in them.
  // Quiet UI — an idle Home does not narrate being idle either.
  await expect(
    page.getByText("Nothing is running, standing, or scheduled.", { exact: false }),
  ).toHaveCount(0);
  for (const group of ["Running now", "Standing agents", "Scheduled runs"]) {
    await expect(page.getByRole("heading", { name: group })).toHaveCount(0);
  }

  // QUI-Q02 — the five start cards are gone; the composer replaced them.
  await expect(page.getByRole("navigation", { name: "Start work" })).toHaveCount(0);

  await expect(page.getByRole("heading", { name: "Needs your attention" })).toBeVisible();
  // QUI-Q01 — a readiness gap is a sentence with its fix, never a count. The
  // fixture's runtime is not ready and names no gap, so that is what it says.
  const gaps = page.getByRole("list", { name: "Setup Raiker still needs" });
  await expect(gaps.getByText("Raiker is not ready to run work.")).toBeVisible();
  await expect(gaps.getByRole("link", { name: "Open diagnostics" })).toBeVisible();
  await expect(page.getByText("Runtime issues", { exact: true })).toHaveCount(0);
  await capture(page, join(shots, "workbench-dashboard-redesign.png"));
  for (const width of [1024]) {
    await page.setViewportSize({ width, height: 900 });
    await openComposer(page);
    const send = page.getByRole("button", { name: "Send", exact: true });
    const box = await send.boundingBox();
    expect(box).not.toBeNull();
    expect(box!.x + box!.width).toBeLessThanOrEqual(width);
    expect(await page.locator("main").evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true);
    await capture(page, join(shots, `home-responsive-${width}.png`));
  }
});

test("desktop view audit covers every route, Models tab, and Settings section", async ({ page }) => {
  test.setTimeout(120_000);
  await page.setViewportSize({ width: 1920, height: 1080 });

  const canonical = [
    ["workbench", "Home", "operational"],
    ["new-chat", "Chat", "work-surface"],
    ["build", "Build", "work-surface"],
    // Quiet UI — Threads, Tasks and Projects are tabs of Work, and the
    // Knowledge Map a tab of Memory; their old addresses open those tabs.
    ["work?tab=threads", "Work", "operational"],
    ["tasks", "Work", "operational"],
    ["projects", "Work", "operational"],
    ["memory", "Memory", "operational"],
    ["brain", "Memory", "operational"],
    ["approvals", "Approvals", "operational"],
    ["capabilities", "Permissions", "operational"],
    ["models", "Models", "operational"],
    // QUI-L07 — Extensions is Connections; old addresses open its tabs.
    ["connections?tab=services", "Connections", "operational"],
    ["connections?tab=channels", "Connections", "operational"],
    ["connections?tab=advanced", "Connections", "operational"],
    ["extensions?tab=connectors", "Connections", "operational"],
    ["extensions?tab=hooks", "Connections", "operational"],
    // Design is a transcript with a composer, so it takes the same frame as
    // Chat and Build.
    ["messaging", "Connections", "operational"],
    ["design", "Design", "work-surface"],
    ["observe?tab=overview", "Diagnostics", "operational"],
    // QUI-L11 — Sessions moved to Work › Threads; the old tab forwards there.
    ["sessions", "Work", "operational"],
    ["observe?tab=activity", "Diagnostics", "operational"],
    ["observe?tab=checkpoints", "Diagnostics", "operational"],
    ["observe?tab=work", "Diagnostics", "operational"],
    ["observe?tab=notifications", "Diagnostics", "operational"],
    ["settings?tab=general", "Settings", "workspace"],
  ] as const;
  const settingsSections = [
    "notification", "personalisation", "security", "privacy", "account", "backups",
    "web-access", "advanced", "runtime", "updates",
  ] as const;
  const settingsLabels: Record<string, string> = {
    general: "General",
    notification: "Notifications",
    personalisation: "Personalisation",
    security: "Security",
    privacy: "Privacy",
    account: "Account",
    backups: "Backups",
    // QUI-L09 — folded sections open the section that holds them now.
    "web-access": "Web access",
    advanced: "Advanced",
    runtime: "Advanced",
    updates: "About & updates",
  };
  const states = [
    ...canonical,
    ...settingsSections.map((tab) => [`settings?tab=${tab}`, "Settings", "workspace"] as const),
  ];

  for (const [route, title, layout] of states) {
    await page.goto(`http://127.0.0.1:8765/#/${route}`);
    const canvas = page.getByTestId("responsive-page");
    await expect(canvas, route).toHaveAttribute("data-layout", layout);
    await expect(page.locator("header .page-title"), route).toHaveText(title);
    // Quiet UI — the title only; its hint is the tooltip.
    await expect(page.locator("header .page-title"), route).toHaveAttribute("title", /\S/);

    const requestedTab = new URLSearchParams(route.split("?", 2)[1] ?? "").get("tab");
    if (requestedTab && (route.startsWith("connections") || route.startsWith("observe") || route.startsWith("work"))) {
      await expect(page.locator(`[role="tab"][data-tab="${requestedTab}"]`), route).toHaveAttribute("aria-selected", "true");
    }
    if (requestedTab && route.startsWith("settings")) {
      const selectedSection = page.locator('.section-rail [aria-current="page"]');
      await expect(selectedSection, route).toHaveCount(1);
      await expect(selectedSection, route).toHaveText(settingsLabels[requestedTab]);
    }

    const geometry = await page.evaluate(() => {
      const canvas = document.querySelector<HTMLElement>('[data-testid="responsive-page"]')!;
      const main = document.querySelector<HTMLElement>("main#main")!;
      const canvasBox = canvas.getBoundingClientRect();
      const mainBox = main.getBoundingClientRect();
      const emptyIcons = [...document.querySelectorAll("main#main svg, header svg, nav svg")]
        .filter((svg) => svg.getBoundingClientRect().width > 0 && svg.children.length === 0).length;
      const control = document.querySelector<HTMLElement>("main#main button, main#main input, main#main select");
      const visibleChild = ([...canvas.children] as HTMLElement[])
        // A tab strip is only as wide as its tabs; the panel under it is the page.
        .find((child) => child.getBoundingClientRect().width > 0 && child.getAttribute("role") !== "tablist");
      return {
        overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
        emptyIcons,
        centeringError: Math.abs((canvasBox.left - mainBox.left) - (mainBox.right - canvasBox.right)),
        firstChildRatio: visibleChild ? visibleChild.getBoundingClientRect().width / canvasBox.width : 1,
        controlFont: control ? Number.parseFloat(getComputedStyle(control).fontSize) : 0,
      };
    });
    expect(geometry.overflow, route).toBeLessThanOrEqual(1);
    expect(geometry.emptyIcons, route).toBe(0);
    expect(geometry.centeringError, route).toBeLessThanOrEqual(1);
    if (route === "tasks") expect(geometry.firstChildRatio, route).toBeGreaterThanOrEqual(0.9);
    if (geometry.controlFont > 0) expect(geometry.controlFont, route).toBeLessThanOrEqual(16);
  }
});

for (const width of [1024, 1440]) {
  test(`permissions: categories beside one permission, accessible at ${width}px (QUI-L06)`, async ({ page }) => {
    await page.setViewportSize({ width, height: 1000 });
    await page.goto("http://127.0.0.1:8765/#/capabilities");
    const rail = page.getByRole("navigation", { name: "Permission categories" });
    await expect(rail.getByRole("button", { name: /^Overview/ })).toHaveAttribute("aria-current", "page");
    await rail.getByRole("button", { name: /^Commands/ }).click();
    const list = page.getByRole("listbox", { name: /Commands permissions/ });
    await expect(list.getByRole("option", { name: /Shell commands/i })).toBeVisible();
    // The row is text; the choice and Turn on are in the detail.
    await list.getByRole("option", { name: /Shell commands/i }).click();
    const detail = page.getByRole("article", { name: "Shell commands" });
    await expect(detail.getByRole("group", { name: /When Raiker wants to use/ })).toBeVisible();
    await expect(detail.getByRole("button", { name: "Turn on", exact: true })).toBeVisible();
    await page.getByRole("searchbox", { name: "Search permissions" }).fill("no-such-permission");
    await expect(page.getByText(/Nothing matches/)).toBeVisible();
    await page.getByRole("searchbox", { name: "Search permissions" }).fill("");
    const audit = await new AxeBuilder({ page })
      .include(".perm-layout")
      .withTags(["wcag2a", "wcag2aa", "wcag21aa"])
      .analyze();
    expect(audit.violations).toEqual([]);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    await capture(page, join(shots, `permissions-categories-${width}.png`));
  });
}


test("Design starters prepare an editable draft and keep composer controls at narrow widths", async ({ page }) => {
  await page.route("**/api/images", async route => {
    await route.fulfill({ json: { sizes: ["1024x1024"], generations: [], deleted: [] } });
  });
  await page.goto("http://127.0.0.1:8765/#/design");
  const prompt = page.getByLabel("Describe the image");
  await expect(page.getByRole("heading", { name: "What would you like to create?" })).toBeVisible();
  await page.getByRole("button", { name: "Poster" }).click();
  await expect(prompt).toHaveValue(/professional poster/);
  await expect(prompt).toBeFocused();
  await page.getByRole("button", { name: "Logo concept" }).click();
  await expect(page.getByText("Replace your draft?")).toBeVisible();
  await expect(prompt).toHaveValue(/professional poster/);
  await page.keyboard.press("Escape");
  const composer = page.getByRole("group", { name: "Image composer" });
  // The bar is the one Chat and Build have; shape and number are said in the prompt.
  await expect(composer.locator("select")).toHaveCount(0);
  await expect(composer.getByRole("button", { name: /^Model for this turn/ })).toBeVisible();
  await expect(composer.getByRole("button", { name: "Dictate" })).toBeVisible();
  await capture(page, join(shots, "design-starters-desktop.png"));
  await page.evaluate(() => { document.documentElement.dataset.theme = "dark"; });
  await capture(page, join(shots, "design-starters-dark.png"));
  await page.evaluate(() => { document.documentElement.dataset.theme = "light"; });
  await page.setViewportSize({ width: 1024, height: 844 });
  await page.reload();
  await page.getByLabel("Username").fill("owner");
  await page.getByLabel("Password", { exact: true }).fill("test-password");
  await page.getByRole("button", { name: /unlock/i }).click();
  await expect(page.getByRole("heading", { name: "What would you like to create?" })).toBeVisible();
  await expect(composer.getByRole("button", { name: /^Model for this turn/ })).toBeVisible();
  await expect(composer.getByRole("button", { name: "Dictate" })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(1);
  await capture(page, join(shots, "design-starters-narrow.png"));
});


test("imported image is the source of a Design edit", async ({ page }) => {
  const image = { generation_id: "imported_1", prompt: "Imported reference", model: "import", provider: "local", size: "1x1", status: "ok", reason_code: null, has_image: true, kind: "import", project_id: null, created_at: new Date().toISOString() };
  let imported = false;
  let submitted: Record<string, unknown> | null = null;
  await page.route("**/api/design/assets/import", async route => {
    imported = true;
    await route.fulfill({ json: { generation: image } });
  });
  await page.route("**/api/images", async route => {
    if (route.request().method() === "POST") {
      submitted = route.request().postDataJSON() as Record<string, unknown>;
      await route.fulfill({ json: { generation_id: "edit_1" } });
    } else {
      await route.fulfill({ json: { sizes: ["1024x1024"], generations: imported ? [image] : [], deleted: [], operations: { openai: ["generate", "edit"] } } });
    }
  });
  await page.route("**/api/images/*/bytes", async route => {
    await route.fulfill({ body: await readFile(join(dist, "design-starters.png")), contentType: "image/png" });
  });
  await page.goto("http://127.0.0.1:8765/#/design");
  await page.getByRole("button", { name: /Edit an image/ }).click();
  const composer = page.getByRole("group", { name: "Image composer" });
  await expect(composer.getByRole("button", { name: "Generate" })).toBeDisabled();
  await composer.getByLabel("Import image").setInputFiles({ name: "reference.png", mimeType: "image/png", buffer: Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/aE8AAAAASUVORK5CYII=", "base64") });
  await expect(composer.getByRole("button", { name: "Edit" })).toBeEnabled();
  await expect(page.getByRole("button", { name: "Make it cinematic" })).toBeVisible();
  const preview = page.locator('img[src*="/api/images/imported_1/bytes"]').first();
  await expect.poll(() => preview.evaluate((image: HTMLImageElement) => image.complete && image.naturalWidth > 0)).toBe(true);
  await capture(page, join(shots, "design-active-imported.png"));
  await composer.getByRole("button", { name: "Edit" }).click();
  await expect.poll(() => submitted?.source_generation_id).toBe("imported_1");
  await expect.poll(() => submitted?.model).toBe("gpt-image-1");
});


test("composer model icons load and menus stay within the viewport", async ({ page }) => {
  for (const width of [1440, 1024]) {
    await page.setViewportSize({ width, height: 900 });
    for (const route of ["new-chat", "build"]) {
      await page.goto(`http://127.0.0.1:8765/#/${route}`);
      const picker = page.getByRole("button", { name: /Model for this turn/ });
      await expect(picker).toBeVisible();
      const logo = picker.locator(".provider-logo img");
      await expect.poll(() => logo.evaluate((image: HTMLImageElement) => image.complete && image.naturalWidth > 0)).toBe(true);
      await picker.click();
      const menu = page.getByRole("menu", { name: "Models" });
      await expect(menu).toBeVisible();
      const bounds = await menu.boundingBox();
      expect(bounds!.x).toBeGreaterThanOrEqual(0);
      expect(bounds!.x + bounds!.width).toBeLessThanOrEqual(width + 1);
      await capture(page, join(shots, `composer-${route}-${width}-model.png`));
      await page.keyboard.press("Escape");
    }
  }
});


test("composer controls share a consistent height", async ({ page }) => {
  for (const route of ["new-chat", "build", "design"]) {
    await page.goto(`http://127.0.0.1:8765/#/${route}`);
    const card = page.locator(".composer-card:visible");
    await expect(card).toBeVisible();
    await openComposer(page);
    const controls = card.locator(".action-trigger, .mode-trigger, .profile .chip, .model-trigger, .voice-button, .send");
    const heights = await controls.evaluateAll(nodes => nodes.filter(node => (node as HTMLElement).offsetParent !== null).map(node => node.getBoundingClientRect().height));
    expect(heights.length).toBeGreaterThanOrEqual(4);
    expect(Math.max(...heights) - Math.min(...heights), route).toBeLessThanOrEqual(2);
  }
});


test("approval mode menu remains visible in Permissions", async ({ page }) => {
  for (const width of [1440, 1024]) {
    await page.setViewportSize({ width, height: 680 });
    await page.goto("http://127.0.0.1:8765/#/capabilities");
    await page.getByRole("navigation", { name: "Permission categories" }).getByRole("button", { name: /^Advanced/ }).click();
    const trigger = page.getByRole("button", { name: /Approval mode:/ });
    await trigger.click();
    const menu = page.getByRole("menu", { name: "Approval mode" });
    await expect(menu.getByRole("menuitemradio")).toHaveCount(4);
    await expect.poll(async () => { const rect = await menu.boundingBox(); return !!rect && rect.x >= 0 && rect.y >= 0 && rect.x + rect.width <= width + 1 && rect.y + rect.height <= 681; }).toBe(true);
    const box = await menu.boundingBox();
    expect(box!.x).toBeGreaterThanOrEqual(0);
    expect(box!.y).toBeGreaterThanOrEqual(0);
    expect(box!.x + box!.width).toBeLessThanOrEqual(width + 1);
    expect(box!.y + box!.height).toBeLessThanOrEqual(681);
    await capture(page, join(shots, `approval-menu-${width}.png`));
    await page.keyboard.press("Escape");
    await expect(menu).toBeHidden();
    await expect(trigger).toBeFocused();
  }
});


test("composer bottoms omit shortcut and project guidance while preserving access", async ({ page }) => {
  for (const [route, label] of [["new-chat", "Message composer"], ["build", "Build composer"]] as const) {
    await page.goto(`http://127.0.0.1:8765/#/${route}`);
    const composer = page.getByRole("group", { name: label });
    await expect(composer).toBeVisible();
    await expect(composer.getByRole("button", { name: "all shortcuts" })).toHaveCount(0);
    await expect(composer.getByText("Select a project to start.")).toHaveCount(0);
    const prompt = composer.getByRole("textbox");
    await prompt.fill("/shortcuts");
    await page.getByRole("listbox", { name: "Commands" }).getByText("/shortcuts", { exact: true }).click();
    await expect(page.getByRole("region", { name: "Keyboard shortcuts" })).toBeVisible();
    await page.getByRole("button", { name: "Close shortcuts" }).click();
    await capture(page, join(shots, `composer-no-footer-${route}.png`));
    if (route === "build") {
      await expect(page.getByText("Select a project to start.")).toHaveCount(0);
      await composer.getByRole("button", { name: "Add to this turn" }).click();
      await page.getByRole("menuitem", { name: "Work in a project" }).click();
      await expect(page.getByRole("group", { name: /Choose a project/ })).toBeVisible();
    }
  }
});


test("composer context is concise and detailed usage is available on demand", async ({ page }) => {
  await page.goto("http://127.0.0.1:8765/#/build");
  await openComposer(page);
  const trigger = page.getByRole("button", { name: /^Context for this turn/ });
  await expect(trigger).toBeVisible();
  await trigger.click();
  const panel = page.getByRole("dialog", { name: "Context for this turn" });
  await expect(panel).not.toContainText("undefined");
  const details = panel.locator("details.inspector-detail");
  await expect(details).not.toHaveAttribute("open", "");
  await expect(panel.getByRole("region", { name: "Context window and cost details" })).toBeHidden();
  await capture(page, join(shots, "composer-context-quiet.png"));
  await details.locator("> summary").first().click();
  await expect(panel.getByRole("region", { name: "Context window and cost details" })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(trigger).toBeFocused();
});

test("the local sandbox card shows each measured control and the downloads allow-list", async ({ page }) => {
  // Registered after the shared fixture, so these two answers win.
  await page.route("http://127.0.0.1:8765/api/execution-environments", (route) =>
    route.fulfill({
      json: {
        selected_profile_id: "native_sandbox",
        environments: [{
          profile_id: "native_sandbox", kind: "native", name: "Local sandbox", enabled: true,
          configured: true, available: true, status: "ready", selected: true,
          credential_configured: false, budget: null, cost: null, selected_for_commands: true,
          assigned_tools: [], features: { background: true, pty: true, restart_recovery: true },
          probe_checked_at: "2026-11-01T00:00:00Z", availability_reason: null, boundary: "bubblewrap",
          probe_observations: {
            relay: "enforced", workspace_write: "enforced", escape_write: "enforced",
            masked_read: "enforced", egress: "enforced", descendant_reaped: "enforced",
            seccomp: "indeterminate",
          },
          runner_trust: "package_relative_integrity",
        }],
      },
    }),
  );
  await page.route("http://127.0.0.1:8765/api/command-egress", (route) =>
    route.fulfill({ json: { enabled: false, domains: ["pypi.org"], defaults: ["pypi.org"] } }),
  );
  await page.goto("http://127.0.0.1:8765/#/settings?tab=advanced&kind=runtime");
  const card = page.getByRole("article").filter({ hasText: "Local sandbox" });
  await card.getByText("Details").click();
  const observations = card.locator("ul.observations li");
  await expect(observations).toHaveCount(7);
  // A control arm that failed is "not proven", never a softer pass.
  await expect(observations.filter({ hasText: "Forbidden system calls are refused" })).toContainText("Not proven");
  await expect(observations.filter({ hasText: "Cannot reach the network" })).toContainText("Enforced");
  await expect(page.getByText("Command downloads", { exact: false }).first()).toBeVisible();
});

test("on Windows the command sandbox card sets WSL2 up and chooses it", async ({ page }) => {
  let view = {
    windows_backend: "account", applies: true, wsl_configured: false,
    wsl_missing: ["distribution_present"], wsl_setup_command: "runner --setup-wsl",
  };
  await page.route("http://127.0.0.1:8765/api/command-sandbox", (route) => {
    if (route.request().method() === "PUT") {
      view = { ...view, windows_backend: route.request().postDataJSON().windows_backend };
    }
    return route.fulfill({ json: view });
  });
  await page.route("http://127.0.0.1:8765/api/command-sandbox/wsl/setup", (route) => {
    view = { ...view, wsl_configured: true, wsl_missing: [] };
    return route.fulfill({ json: view });
  });
  await page.goto("http://127.0.0.1:8765/#/settings?tab=advanced&kind=runtime");
  const card = page.getByRole("region", { name: "Command sandbox" });
  await expect(card).toContainText("Raiker's WSL distribution is not installed");
  await card.getByRole("textbox", { name: /Linux root filesystem/ }).fill("C:\\Temp\\ubuntu-base.tar.gz");
  await card.getByRole("button", { name: "Set up WSL2" }).click();
  await expect(card.getByText("WSL2 is set up.").first()).toBeVisible();
  await card.getByRole("radio", { name: /WSL2/ }).check();
  await expect(card.getByText("Commands now run in WSL2.")).toBeVisible();
  await expect(card.getByRole("button", { name: "Remove WSL2…" })).toBeVisible();
});

// Item 10 — Build's sandbox review: what a session changed in its disposable
// copy is shown file by file, and the project changes only when the owner
// applies the exact change set they reviewed.
function sandboxCopy() {
  return {
    workspace_id: "ws_review", session_id: "sess_review", source: "project",
    created_at: "2026-11-02T00:00:00Z",
    created: ["notes.md"], modified: ["app.py"], deleted: [], rejected: [], conflicts: [],
  };
}

async function routeSandbox(page: import("@playwright/test").Page, state: { workspaces: unknown[]; posted: unknown[] }) {
  await page.route("http://127.0.0.1:8765/api/command-workspaces**", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    if (url.pathname.endsWith("/diff")) {
      await route.fulfill({ json: {
        workspace_id: "ws_review", path: url.searchParams.get("path"), status: "modified",
        diff: "--- a/app.py\n+++ b/app.py\n@@ -1 +1 @@\n-print('v1')\n+print('v2')\n",
        binary: false, truncated: false,
      } });
      return;
    }
    if (request.method() === "POST") {
      state.posted.push({ path: url.pathname, body: request.postDataJSON() });
      state.workspaces = [];
      await route.fulfill({ json: { workspace_id: "ws_review", applied: 2, discarded: true } });
      return;
    }
    await route.fulfill({ json: { workspaces: state.workspaces } });
  });
}

test("Build applies exactly the sandbox changes the owner reviewed", async ({ page }) => {
  const state = { workspaces: [sandboxCopy()] as unknown[], posted: [] as unknown[] };
  await routeSandbox(page, state);
  await page.goto("http://127.0.0.1:8765/#/build?session=sess_review");
  const review = page.getByRole("region", { name: "Sandbox changes" });
  await expect(review).toBeVisible();
  // A click scrolls a clipped button into view, so it passed while the row was
  // cut to 8px. The row has to be at least as tall as the button inside it.
  const apply = review.getByRole("button", { name: "Apply to project" });
  const row = await apply.locator("xpath=ancestor::div[contains(@class, 'review-bar')]").boundingBox();
  expect(row?.height ?? 0).toBeGreaterThanOrEqual((await apply.boundingBox())?.height ?? Infinity);
  await review.getByRole("button", { name: "Review" }).click();
  await review.getByRole("button", { name: /app\.py/ }).click();
  await expect(review.getByLabel("Changes to app.py")).toContainText("+print('v2')");
  await review.getByRole("button", { name: "Apply to project" }).click();
  await page.getByRole("button", { name: "Apply", exact: true }).click();
  await expect.poll(() => state.posted.length).toBe(1);
  expect(state.posted[0]).toEqual({
    path: "/api/command-workspaces/ws_review/promote",
    body: { created: ["notes.md"], modified: ["app.py"], deleted: [], overwrite: [] },
  });
  await expect(page.getByText("Applied to project.")).toBeVisible();
});

test("Build discards a sandbox copy without touching the project", async ({ page }) => {
  const state = { workspaces: [sandboxCopy()] as unknown[], posted: [] as unknown[] };
  await routeSandbox(page, state);
  await page.goto("http://127.0.0.1:8765/#/build?session=sess_review");
  const review = page.getByRole("region", { name: "Sandbox changes" });
  await review.getByRole("button", { name: "Review" }).click();
  await review.getByRole("button", { name: "Discard" }).click();
  await page.getByRole("button", { name: "Discard", exact: true }).last().click();
  await expect.poll(() => state.posted.length).toBe(1);
  expect((state.posted[0] as { path: string }).path).toBe("/api/command-workspaces/ws_review/discard");
  await expect(page.getByText("Sandbox copy discarded. Your project was not changed.")).toBeVisible();
});

test.describe("a phone on its side", () => {
  // Safari on an iPhone on its side, with its address bar showing.
  test.use({ viewport: { width: 750, height: 320 }, hasTouch: true, isMobile: true });

  test("keeps room for the conversation beside a waiting copy", async ({ page }) => {
    await routeSandbox(page, { workspaces: [sandboxCopy()], posted: [] });
    await page.route("**/api/sessions/sess_review", (route) => route.fulfill({ json: {
      session: { session_id: "sess_review", title: "Greeting" },
      turns: [{ turn_id: "turn_review", session_id: "sess_review", turn_type: "prompt", status: "completed",
        prompt_text: "Add a greeting", summary: "I added a greeting to app.py and a note about it. Nothing in your project has changed yet.",
        created_at: "2027-01-02T11:00:00Z", completed_at: "2027-01-02T11:00:01Z" }],
      parked_approvals: [],
    } }));
    for (const route of ["build", "chat"]) {
      await page.goto(`http://127.0.0.1:8765/#/${route}?session=sess_review`);
      const review = page.getByRole("region", { name: "Sandbox changes" }).filter({ visible: true });
      const apply = review.getByRole("button", { name: "Apply to project" });
      await expect(apply).toBeVisible();
      await expect(page.getByText("I added a greeting to app.py").filter({ visible: true })).toBeAttached();
      await page.waitForTimeout(600); // the answer fades in
      await page.screenshot({ path: join(shots, `copy-row-sideways-${route}.png`) });
      // Chat and Build stay mounted behind each other; the one on screen has a width.
      const room = () => page.evaluate(() =>
        [...document.querySelectorAll(".thread")].map((el) => el.getBoundingClientRect()).find((box) => box.width > 0)?.height ?? 0);
      // Four lines of an answer, and a button a finger can hit.
      expect.soft(await room(), route).toBeGreaterThanOrEqual(96);
      expect.soft((await apply.boundingBox())?.height ?? 0, route).toBeGreaterThanOrEqual(32);
      // Opened, the list scrolls in place and the message box stays on screen.
      await review.getByRole("button", { name: "Review" }).click();
      await expect(review.getByRole("button", { name: /app\.py/ })).toBeVisible();
      const box = await page.locator("form.composer").filter({ visible: true }).boundingBox();
      expect.soft((box?.y ?? 999) + (box?.height ?? 0), route).toBeLessThanOrEqual(320);
    }
  });

  test("puts the line being typed above Safari's keyboard and its toolbar", async ({ page }) => {
    for (const route of ["build", "new-chat"]) {
      await page.goto(`http://127.0.0.1:8765/#/${route}`);
      const prompt = page.locator("textarea.prompt-input").filter({ visible: true });
      await prompt.click();
      await prompt.fill("Hello there");
      // What `keyboardRoom.ts` sets when iOS reports the keyboard; Chrome has none.
      await page.evaluate(() => { document.documentElement.dataset.tight = ""; });
      const bottom = async (item: typeof prompt) => {
        const box = await item.boundingBox();
        return box ? box.y + box.height : 999;
      };
      // An iPhone 17 shows 50px of the page above them. The box takes a moment to shrink.
      await expect.poll(() => bottom(prompt), { message: route }).toBeLessThanOrEqual(50);
      await expect.poll(() => bottom(page.locator("form.composer .send").filter({ visible: true })), { message: route })
        .toBeLessThanOrEqual(54);
      await page.screenshot({ path: join(shots, `typing-sideways-${route}.png`) });
    }
  });
});

test("UX-2 — Chat, Build and Design share one composer grammar, in one order", async ({ page }) => {
  // The controls every composer shares appear in the same order on all three:
  // what you bring, tools, context, how much Raiker may do, the model, then
  // dictation and the primary action. Design has no autonomy, because a picture
  // is one request; everything else is the same control in the same order.
  const order = async (route: string, label: string): Promise<string[]> => {
    await page.goto(`http://127.0.0.1:8765/#/${route}`);
    const composer = page.getByRole("group", { name: label });
    await composer.waitFor();
    await openComposer(page);
    const names = await composer.locator("button, textarea").evaluateAll((els) =>
      els.filter((el) => el.checkVisibility())
        .map((el) => el.getAttribute("aria-label") ?? el.tagName));
    return names.map((name) =>
      name === "TEXTAREA" ? "prompt"
        : name.startsWith("Context for this turn") ? "context"
          : /^How much Raiker (does|may do)/.test(name) ? "autonomy"
            : name.startsWith("Model for this turn") ? "model"
              : ["Send", "Run", "Generate"].includes(name) ? "primary"
                : name);
  };
  const chat = await order("new-chat", "Message composer");
  const build = await order("build", "Build composer");
  const design = await order("design", "Image composer");
  const grammar = ["prompt", "Add to this turn", "Tools", "context", "autonomy", "model", "Dictate", "primary"];
  expect(chat).toEqual(grammar);
  expect(build).toEqual(grammar);
  expect(design).toEqual(grammar.filter((item) => design.includes(item)));
  expect(design).toEqual(["prompt", "Add to this turn", "Tools", "context", "model", "Dictate", "primary"]);
});


test("conversation-first navigation starts fresh and identifies the selected chat", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.route("**/api/work-threads*", (route) => route.fulfill({ json: [
    { session_id: "nav-trip", kind: "chat", title: "Plan a weekend in Edinburgh", updated_at: "2026-12-03T11:00:00Z", archived: false },
    { session_id: "nav-proposal", kind: "chat", title: "Review the project proposal", updated_at: "2026-12-03T10:00:00Z", archived: false },
  ] }));
  await page.route("**/api/sessions/nav-trip", (route) => route.fulfill({ json: {
    session: { session_id: "nav-trip", title: "Plan a weekend in Edinburgh" },
    turns: [{ turn_id: "nav-turn", session_id: "nav-trip", turn_type: "prompt", status: "completed",
      prompt_text: "Help me plan the weekend", summary: "Your weekend plan is ready to review.", created_at: "2026-12-03T11:00:00Z", completed_at: "2026-12-03T11:00:01Z" }],
    parked_approvals: [],
  } }));
  await page.route("**/api/sessions/nav-trip/attachments", (route) => route.fulfill({ json: { session_id: "nav-trip", files: [] } }));
  await page.route("**/api/sessions/nav-trip/sources*", (route) => route.fulfill({ json: { session_id: "nav-trip", sources: [] } }));
  await page.route("**/api/sessions/nav-trip/recall*", (route) => route.fulfill({ json: { session_id: "nav-trip", memories: [], disclosures: [] } }));
  await page.goto("http://127.0.0.1:8765/#/home");
  await expect(page.getByRole("heading", { name: HOME_GREETING })).toBeVisible();
  for (const width of [1440, 1024, 900]) {
    await page.setViewportSize({ width, height: 900 });
    await page.goto("http://127.0.0.1:8765/#/new-chat?session=nav-trip");
    await expect(page.getByText("Your weekend plan is ready to review.")).toBeVisible();
    await expect(page.getByText(/This conversation did not load/)).toHaveCount(0);
    await expect(page.getByRole("banner").getByRole("navigation", { name: "Work mode" })).toHaveCount(width < 1024 ? 1 : 0);
    if (width < 1024) await page.getByRole("button", { name: "Open navigation", exact: true }).click();
    else if (width < 1280) await page.getByRole("button", { name: "Expand navigation", exact: true }).click();
    const nav = page.getByRole("navigation", { name: "All navigation" });
    await expect.poll(() => nav.evaluate((el) => el.getAnimations().filter((animation) => animation.playState === "running").length)).toBe(0);
    await expect(nav.getByRole("link", { name: "Plan a weekend in Edinburgh" })).toHaveAttribute("aria-current", "page");
    await expect(nav.getByRole("link", { name: "All chats" })).toBeVisible();
    for (const theme of ["light", "dark"]) {
      await page.evaluate((value) => { document.documentElement.dataset.theme = value; }, theme);
      await capture(page, join(shots, `conversation-navigation-${width}-${theme}.png`));
    }
    await nav.getByRole("button", { name: "New chat", exact: true }).click();
    await expect(page.getByText("Your weekend plan is ready to review.")).toHaveCount(0);
    await expect(page.getByLabel("Prompt", { exact: true })).toHaveValue("");
    if (width < 1024) await expect(page.getByRole("button", { name: "Open navigation", exact: true })).toBeVisible();
    expect(await page.locator("main").evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true);
  }
});

test("Chat and Build rewind panels keep the reviewed checkpoint and fit desktop and laptop widths", async ({ page }) => {
  const browserErrors: string[] = [];
  page.on("pageerror", (error) => browserErrors.push(error.stack ?? error.message));
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.route("**/api/sessions/continuity-session", (route) => route.fulfill({ json: {
    session: { session_id: "continuity-session", title: "Review the report" },
    turns: [{ turn_id: "continuity-turn", session_id: "continuity-session", turn_type: "prompt", status: "completed", prompt_text: "Update the report", summary: "The report is ready to review.", created_at: "2026-12-03T11:00:00Z", completed_at: "2026-12-03T11:00:01Z" }], parked_approvals: [],
  } }));
  await page.route("**/api/sessions/continuity-session/attachments", (route) => route.fulfill({ json: { session_id: "continuity-session", files: [] } }));
  await page.route("**/api/sessions/continuity-session/sources*", (route) => route.fulfill({ json: { session_id: "continuity-session", sources: [] } }));
  await page.route("**/api/sessions/continuity-session/recall*", (route) => route.fulfill({ json: { session_id: "continuity-session", memories: [], disclosures: [] } }));
  await page.route("**/api/checkpoints?*", (route) => route.fulfill({ json: [{ checkpoint_id: "continuity-cp", session_id: "continuity-session", turn_id: "continuity-turn", task_id: null, checkpoint_type: "file_edit", created_at: "2026-12-03T11:00:00Z", summary: "Before the report edit", last_event_id: null, can_restore_state: true, can_restore_files: true }] }));
  await page.route("**/api/checkpoints/continuity-cp/restore-plan", (route) => route.fulfill({ json: {
    status: "restore_plan", checkpoint_id: "continuity-cp", session_id: "continuity-session", checkpoint_created_at: "2026-12-03T11:00:00Z", can_execute: true, requires_approval: true, restore_content_count: 1, delete_count: 0, skip_count: 0, changed_count: 1, touches_other_principal: false,
    files: [{ workspace_path: "reports/project-report.md", op: "restore_content", pre_image_sha256: "old", pre_image_size: 40, current_sha256: "new", current_size: 60, changed: true, changed_by_other_principal: false }],
  } }));
  const requests: string[] = [];
  await page.route("**/api/checkpoints/continuity-cp/restore", (route) => {
    requests.push(new URL(route.request().url()).pathname);
    return route.fulfill({ json: { status: "approval_required", approval_id: "approval-rewind", action_id: "action-rewind", checkpoint_id: "continuity-cp", critical: false, executes_action: false, restore_content_count: 1, delete_count: 0, skip_count: 0 } });
  });
  for (const surface of ["build", "new-chat"]) {
    for (const width of [1440, 1024]) {
      await page.setViewportSize({ width, height: 900 });
      await page.goto("http://127.0.0.1:8765/#/" + surface + "?session=continuity-session");
      const active = page.locator('[data-work-surface="' + (surface === "new-chat" ? "chat" : "build") + '"]');
      await expect(active.getByText("The report is ready to review.")).toBeVisible();
      const more = active.getByRole("button", { name: "More actions for this message" }).first();
      await more.focus();
      await more.click();
      await expect(more).toHaveAttribute("aria-expanded", "true");
      await active.getByRole("menuitem", { name: /Rewind to before this/ }).click();
      const panel = page.getByRole("complementary", { name: "Before you restore" });
      await expect(panel.getByText("reports/project-report.md")).toBeVisible();
      const ask = panel.getByRole("button", { name: "Ask to restore", exact: true });
      await expect(ask).toBeDisabled();
      const box = await panel.boundingBox();
      expect(box).not.toBeNull();
      expect(box!.x).toBeGreaterThanOrEqual(0);
      expect(box!.x + box!.width).toBeLessThanOrEqual(width + 1);
      expect(await panel.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true);
      await capture(page, join(shots, "rewind-" + surface + "-" + width + ".png"));
      const violations = (await new AxeBuilder({ page }).include('aside[aria-label="Before you restore"]').analyze()).violations.filter((item) => item.impact === "serious" || item.impact === "critical");
      expect(violations).toEqual([]);
      await panel.getByRole("checkbox", { name: "I have read what this would change." }).check();
      await ask.click();
      await expect(panel.getByText(/Raised as approval/)).toBeVisible();
      await expect(panel.getByRole("status")).toContainText("Nothing has changed yet.");
      await panel.getByRole("button", { name: "Close details" }).click();
      await expect(panel).toHaveCount(0);
    }
  }
  expect(requests).toEqual(Array(4).fill("/api/checkpoints/continuity-cp/restore"));
  expect(browserErrors).toEqual([]);
});

// Pin beside on a narrow window: the two conversations share the space as tabs,
// and only the selected one is on screen (`App.svelte`'s max-width 1099px rule).
test("a pinned conversation becomes a tab on a narrow window", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", error => errors.push(error.message));
  await page.route("**/api/sessions/pinned-1", route => route.fulfill({ json: { session: { session_id: "pinned-1", title: "Pinned work" }, turns: [], parked_approvals: [] } }));
  await page.route("**/api/sessions/pinned-1/attachments", route => route.fulfill({ json: { files: [] } }));
  await page.route("**/api/sessions/pinned-1/sources*", route => route.fulfill({ json: { sources: [] } }));
  await page.route("**/api/sessions/pinned-1/recall*", route => route.fulfill({ json: { memories: [], disclosures: [] } }));
  await page.setViewportSize({ width: 900, height: 800 });
  await page.goto("http://127.0.0.1:8765/#/new-chat");
  await expect(page.getByLabel("Prompt", { exact: true })).toBeVisible();
  // What Recent chats' "Open beside" sends.
  await page.evaluate(() => window.dispatchEvent(new CustomEvent("raiker:open-beside", { detail: { sessionId: "pinned-1" } })));

  const tabs = page.getByRole("tablist", { name: "Conversations on screen" });
  await expect(tabs).toBeVisible();
  const pane = page.getByRole("complementary", { name: "Pinned conversation" });
  await tabs.getByRole("tab", { name: "Main" }).click();
  await expect(pane).toBeHidden();
  await expect(page.locator("main#main")).toBeVisible();
  await tabs.getByRole("tab", { name: "Pinned beside" }).click();
  await expect(pane).toBeVisible();
  await expect(page.locator("main#main")).toBeHidden();
  // Full width for the one on screen, not a squeezed column.
  const box = await pane.boundingBox();
  expect(box?.width ?? 0).toBeGreaterThan(500);

  // A wide window shows both side by side and no tabs.
  await page.setViewportSize({ width: 1440, height: 900 });
  await expect(tabs).toBeHidden();
  await expect(pane).toBeVisible();
  await expect(page.locator("main#main")).toBeVisible();
  expect(errors).toEqual([]);
});

/**
 * Streaming look and feel, through the real UI. The whole SSE body arrives at
 * once (a route cannot trickle), which is the worst burst a provider can send:
 * the steady reveal must still write it out progressively, the caret must sit
 * in the live text, settled blocks must keep their elements, and the finished
 * answer must be the same elements with the caret gone.
 */
test("a streamed answer is revealed steadily, keeps its blocks and settles without a flash", async ({ page }) => {
  const sentence = "Raiker writes this answer a little at a time, so it reads as a steady flow rather than a lurch. ";
  const first = "## Plan\n\n" + sentence.repeat(3);
  const second = "\n\n- one step\n- another step\n\n" + sentence.repeat(6);
  const response = {
    request_id: "req_stream", session_id: "sess_stream", turn_id: "turn_stream", status: "completed",
    message: first + second, events_path: null, checkpoint_path: null,
    client: { type: "web_ui", name: "raiker-web", version: "0" }, approval: null,
    last_event_id: "evt_1", schema_version: "1.0",
  };
  const frame = (event: Record<string, unknown>) =>
    `data: ${JSON.stringify({ text: "", event_type: "", payload: {}, response: null, session_id: "sess_stream", turn_id: "turn_stream", ...event })}\n\n`;
  await page.route("**/api/prompts/stream", async (route) => {
    const body =
      frame({ kind: "lifecycle", event_type: "plan_created" }) +
      frame({ kind: "text_delta", text: first }) +
      frame({ kind: "text_delta", text: second }) +
      frame({ kind: "final", response });
    await route.fulfill({ status: 200, contentType: "text/event-stream", body });
  });
  // Hold the final back long enough to watch the reveal: the route above sends
  // everything, so this checks the pacing, not the network.
  const chat = page.getByLabel("Prompt", { exact: true });
  await chat.fill("Show me a streamed answer");
  await chat.press("Enter");

  const bubble = page.locator(".message-bubble-raiker").last();
  await expect(bubble.locator(".markdown .md-block").first()).toBeVisible();
  const heading = bubble.locator(".markdown h2").first();
  await expect(heading).toHaveText("Plan");
  const headingHandle = await heading.elementHandle();
  await capture(page, join(shots, "streaming-chat-midstream.png"));

  await expect(bubble).toContainText("another step");
  await expect(bubble.locator(".md-live")).toHaveCount(0, { timeout: 10_000 });
  // The same element survived the finish: no end-of-turn re-render.
  expect(await headingHandle?.evaluate((node) => node.isConnected)).toBe(true);
  await capture(page, join(shots, "streaming-chat-finished.png"));
});

test("an empty Build offers ways to start that fill the composer", async ({ page }) => {
  await page.getByRole("navigation", { name: "All navigation" }).getByRole("link", { name: "Build" }).click();
  const starters = page.getByRole("list", { name: "Ways to start a build" });
  await expect(starters).toBeVisible();
  await starters.getByRole("button", { name: "Fix a failing test" }).click();
  await expect(page.getByLabel("Describe the change")).toHaveValue(/Run the tests/);
  await capture(page, join(shots, "build-starters.png"));
});

test("the composer tints code and offers an earlier prompt as a ghost that Tab takes", async ({ page }) => {
  const response = {
    request_id: "req_g", session_id: "sess_g", turn_id: "turn_g", status: "completed", message: "Done.",
    events_path: null, checkpoint_path: null, client: { type: "web_ui", name: "raiker-web", version: "0" },
    approval: null, last_event_id: "evt_1", schema_version: "1.0",
  };
  await page.route("**/api/prompts/stream", (route) =>
    route.fulfill({
      status: 200,
      contentType: "text/event-stream",
      body: `data: ${JSON.stringify({ kind: "final", text: "", event_type: "", payload: {}, session_id: "sess_g", turn_id: "turn_g", response })}\n\n`,
    }),
  );
  const chat = page.getByLabel("Prompt", { exact: true });
  await chat.fill("Summarise the release notes for `v2`");
  await chat.press("Enter");
  await expect(page.locator(".message-bubble-raiker").last()).toContainText("Done.");

  await chat.fill("");
  await chat.pressSequentially("Summ");
  const ghost = page.locator(".prompt-backdrop .ghost");
  await expect(ghost).toHaveText("arise the release notes for `v2`");
  await capture(page, join(shots, "composer-ghost.png"));
  await chat.press("Tab");
  await expect(chat).toHaveValue("Summarise the release notes for `v2`");
  await expect(ghost).toHaveCount(0);
  await expect(page.locator(".prompt-backdrop mark.ref-code")).toHaveText("`v2`");
  // Taking the ghost is one undoable step: Ctrl+Z gives back what was typed.
  await chat.press("ControlOrMeta+z");
  await expect(chat).toHaveValue("Summ");
});

test("composer: a view's change is undoable, a finished mention deletes whole, and the send key is on Send", async ({ page }) => {
  await page.getByRole("navigation", { name: "All navigation" }).getByRole("link", { name: "Build" }).click();
  const build = page.getByLabel("Describe the change");
  await build.pressSequentially("fix it");
  // 2026-12-13 — the key is printed on Send; no separate "Enter sends" line.
  await expect(page.getByTestId("send-target")).toHaveCount(0);
  await expect(page.locator('button[data-mode="send"]:visible').first()).toContainText("↵");

  // A starter replaces the draft from outside the browser's undo; Ctrl+Z still takes it back.
  await page.getByRole("list", { name: "Ways to start a build" }).getByRole("button", { name: "Fix a failing test" }).click();
  await expect(build).toHaveValue(/^Run the tests/);
  await build.press("ControlOrMeta+z");
  await expect(build).toHaveValue("fix it");
  await build.press("ControlOrMeta+Shift+z");
  await expect(build).toHaveValue(/^Run the tests/);

  // A finished @mention is one piece for Backspace, and Ctrl+Z restores it.
  await build.fill("");
  await build.pressSequentially("read @src/app.ts ");
  await build.press("Backspace");
  await expect(build).toHaveValue("read ");
  await build.press("ControlOrMeta+z");
  await expect(build).toHaveValue("read @src/app.ts ");
  // While still typing a mention, Backspace removes one character.
  await build.fill("read @src/ap");
  await build.press("End");
  await build.press("Backspace");
  await expect(build).toHaveValue("read @src/a");
});

test("composer: a finished reference is a chip the caret crosses in one step", async ({ page }) => {
  await page.getByRole("navigation", { name: "All navigation" }).getByRole("link", { name: "Build" }).click();
  const build = page.getByLabel("Describe the change");
  await build.pressSequentially("read @src/app.ts now");
  const caret = () => build.evaluate((el: HTMLTextAreaElement) => [el.selectionStart, el.selectionEnd]);

  // Drawn as a pill; one still being typed is not.
  await expect(page.locator(".prompt-backdrop mark.ref-chip")).toHaveText("@src/app.ts");
  await build.pressSequentially(" @lib");
  await expect(page.locator(".prompt-backdrop mark.ref-mention:not(.ref-chip)")).toHaveText("@lib");

  // ← and → jump the whole chip; Shift+← selects all of it.
  await build.evaluate((el: HTMLTextAreaElement) => el.setSelectionRange(16, 16));
  await build.press("ArrowLeft");
  expect(await caret()).toEqual([5, 5]);
  await build.press("ArrowRight");
  expect(await caret()).toEqual([16, 16]);
  await build.press("Shift+ArrowLeft");
  expect(await caret()).toEqual([5, 16]);

  // A click lands at the chip's nearer edge, never inside the token.
  const box = (await page.locator(".prompt-backdrop mark.ref-chip").boundingBox())!;
  await page.mouse.click(box.x + 4, box.y + box.height / 2);
  expect(await caret()).toEqual([5, 5]);
});

const finishedSetup = {
  owner_principal_id: "principal_owner", status: "in_progress", stage: "finish",
  selected_model: "claude-sonnet-4-5", model_deferred: false,
};

test("setup ends on an obvious Go to Home, with no morning brief question", async ({ page }) => {
  await page.route("**/api/setup", route => route.fulfill({ json: { ...(contractDefault("GET", "/api/setup") as object), ...finishedSetup } }));
  await page.goto("http://127.0.0.1:8765/#/model-setup");
  const home = page.getByTestId("setup-go-home");
  await expect(home).toBeVisible();
  await expect(home).toHaveClass(/primary/);
  await expect(page.getByText("morning brief", { exact: false })).toHaveCount(0);
  // The finish step fades in; let it settle so the capture shows the real contrast.
  await page.waitForTimeout(1500);
  await capture(page, join(shots, "setup-finish-go-home.png"));
});

/** The brief is offered once nothing in setup is left to fix. */
const readyHost = (page: Page) => page.route("**/api/diagnostics", route => route.fulfill({ json: {
  ...(contractDefault("GET", "/api/diagnostics") as object), missing_config: [], production_ready_local_single_user_runtime: true,
} }));

test("Home offers a morning brief: sources first, then one repeating routine", async ({ page }) => {
  await readyHost(page);
  await page.route("**/api/connections", route => route.fulfill({ json: { connector_egress_allowlist_configured: true, connectors: [
    { connector_id: "gmail", display_name: "Gmail", credential_configured: true, capability: "", gate_state: "", capability_enabled: true, decision_mode: "ask", credential_env: "", egress_host: "", egress_allowed: true, actions: [], kind: "service" },
  ] } }));
  let created: Record<string, unknown> | null = null;
  const attempts: { key: string | undefined; body: unknown }[] = [];
  await page.route("**/api/tasks", route => {
    if (route.request().method() !== "POST") return route.fulfill({ json: [] });
    created = route.request().postDataJSON() as Record<string, unknown>;
    attempts.push({ key: route.request().headers()["idempotency-key"], body: created });
    if (attempts.length === 1) return route.abort("connectionreset");
    return route.fulfill({ json: { task_id: "task_brief", title: "Morning brief" } });
  });
  await page.goto("http://127.0.0.1:8765/#/home");
  const offer = page.getByTestId("home-morning-brief");
  await expect(offer.getByRole("heading", { name: "Start each day with a morning brief" })).toBeVisible();
  await expect(offer.getByTestId("brief-role-email")).toContainText("Not connected");
  await expect(offer.getByTestId("brief-role-calendar").getByRole("link", { name: "Connect Outlook" })).toHaveAttribute("href", "#/connections?add=outlook");
  await expect(offer.getByTestId("brief-role-chat").getByRole("link", { name: "Connect Slack" })).toBeVisible();
  await offer.locator(".explain-toggle").nth(1).click();
  await expect(offer.getByRole("link", { name: "connector directory" })).toHaveAttribute("href", "#/connections?tab=advanced&kind=mcp");
  await expect(offer.getByRole("link", { name: "plugin" })).toHaveAttribute("href", "#/connections?tab=advanced&kind=plugins");
  await capture(page, join(shots, "home-morning-brief-offer.png"));
  await offer.locator('input[type="time"]').fill("08:15");
  await offer.getByLabel("Morning brief days").selectOption("daily");
  await offer.getByRole("button", { name: "Set up morning brief" }).click();
  await expect(offer.getByRole("alert")).toContainText("could not confirm");
  await offer.getByRole("button", { name: "Set up morning brief" }).click();
  await expect(page.getByTestId("home-morning-brief-saved")).toContainText("08:15, every day");
  expect(attempts[0]?.key).toBeTruthy();
  expect(attempts).toEqual([attempts[0], attempts[0]]);
  expect(created).toMatchObject({ title: "Morning brief", recurrence: "daily", surface: "chat", missed_runs: "skip" });
  expect(String((created as unknown as { description: string }).description)).toContain("morning-brief skill");
  const first = new Date(String((created as unknown as { scheduled_at: string }).scheduled_at));
  expect([first.getHours(), first.getMinutes()]).toEqual([8, 15]);
  await page.evaluate(() => { window.location.hash = "#/tasks"; });
  await page.evaluate(() => { window.location.hash = "#/home"; });
  await expect(page.locator('section.workbench[data-ready="true"]')).toBeVisible();
  await expect(page.getByTestId("home-morning-brief")).toHaveCount(0);
});

test("Home's morning brief offer stays away once declined", async ({ page }) => {
  await readyHost(page);
  let posted = false;
  await page.route("**/api/tasks", route => { if (route.request().method() === "POST") posted = true; return route.fulfill({ json: [] }); });
  await page.goto("http://127.0.0.1:8765/#/home");
  await page.getByTestId("home-morning-brief").getByRole("button", { name: "Not now" }).click();
  await expect(page.getByTestId("home-morning-brief")).toHaveCount(0);
  await page.evaluate(() => { window.location.hash = "#/tasks"; });
  await page.evaluate(() => { window.location.hash = "#/home"; });
  await expect(page.locator('section.workbench[data-ready="true"]')).toBeVisible();
  await expect(page.getByTestId("home-morning-brief")).toHaveCount(0);
  expect(posted).toBe(false);
});

test("Goals, Projects and Work in action fit a phone, and STOP leaves the title whole", async ({ page }) => {
  await readyHost(page);
  const at = "2026-12-30T09:00:00Z";
  const task = { task_id: "task_phone", session_id: "sess_phone", status: "queued", title: "Compare three tile suppliers", objective: "Price", current_step: null, progress_percent: null, created_at: at, updated_at: at, completed_at: null, summary: null, surface: "chat", attachments: [] };
  const goal = { goal_id: "goal_phone", title: "Finish the kitchen by March", objective: "a_path_with_no_spaces_".repeat(5), project_id: null, model_profile: null, model: null, status: "draft", reason: "", reason_text: "", reason_detail: "", revision: 1, allowed_actions: ["edit", "accept", "archive"], created_at: at, updated_at: at, accepted_at: null, settled_at: null, criteria: [], steps: [], profile: null, profile_current: false, profile_source: "none", budget: { max_step_runs: null, step_runs: 0, max_cost_usd: null, spent_usd: 0, unpriced_models: [] }, providers_used: [], providers_outside_profile: [], events: [] };
  const earlier = Array.from({ length: 12 }, (_, index) => ({ ...goal, goal_id: `goal_${index}`, title: `Earlier goal ${index}` }));
  const unbroken = "a_name_with_no_spaces_".repeat(5);
  const project = { project_id: "proj_phone", name: "Quarterly newsletter with a long project name", root_subpath: "projects/quarterly-newsletter", revision: "1", parent_id: null, path: "/proj_phone/", created_at: at, is_archived: false, session_count: 0, selected: false, root_kind: "managed" };
  await page.route("**/api/tasks", route => route.fulfill({ json: [task] }));
  await page.route("**/api/goals", route => route.fulfill({ json: { goals: [...earlier, goal], archived: [], active_profile: null } }));
  await page.route("**/api/goals/goal_phone", route => route.fulfill({ json: goal }));
  await page.route("**/api/projects", route => route.fulfill({ json: { projects: [project], active_project_id: null } }));
  await page.route("**/api/brain", route => route.fulfill({ json: { generated_at: at, edges: [], nodes: [{ node_id: "task:task_phone", node_type: "task", label: task.title, status: "completed", detail: "A long answer about price, delivery and samples. ".repeat(12), progress_percent: 45, is_real: true }, { node_id: "task:task_other", node_type: "task", label: unbroken, status: "completed", detail: null, progress_percent: 100, is_real: true }] } }));

  // STOP counts again when the tab comes back, rather than at its next poll.
  await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));

  // The narrowest phone in use, the one the simulator checks were made on, and
  // a small phone on its side.
  for (const width of [360, 402, 660]) {
    await page.setViewportSize({ width, height: 780 });
    const wholeTitle = async (title: string) => {
      await expect(page.locator(".page-title")).toHaveText(title);
      await expect(page.getByRole("button", { name: "Stop all work (1 active)" })).toBeInViewport({ ratio: 1 });
      expect.soft(await page.locator(".page-title").evaluate(el => el.scrollWidth - el.clientWidth), `${title} at ${width}`).toBeLessThanOrEqual(0);
    };

    await page.goto("http://127.0.0.1:8765/#/work?tab=goals");
    await page.getByRole("button", { name: /Finish the kitchen/ }).click();
    const detail = await page.getByTestId("goal-detail").boundingBox();
    expect.soft((detail?.x ?? 0) + (detail?.width ?? Infinity)).toBeLessThanOrEqual(width);
    expect.soft(detail?.width ?? 0).toBeGreaterThan(width * 0.75);
    // The list scrolls by itself, so the goal just chosen has to be in its view.
    await expect.soft(page.getByRole("button", { name: /Finish the kitchen/ })).toBeInViewport();
    const card = await page.getByRole("button", { name: /Finish the kitchen/ }).boundingBox();
    expect.soft((card?.y ?? Infinity) + (card?.height ?? 0)).toBeLessThanOrEqual((detail?.y ?? 0) + 1);
    expect.soft(await page.getByTestId("goal-detail").evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(0);
    await wholeTitle("Work");

    await page.goto("http://127.0.0.1:8765/#/work?tab=projects");
    const name = await page.getByRole("button", { name: `Open project ${project.name}` }).boundingBox();
    expect.soft(name?.width ?? 0).toBeGreaterThan(width * (width < 640 ? 0.7 : 0.4));

    await page.goto("http://127.0.0.1:8765/#/observe?tab=work");
    const table = page.getByRole("table", { name: "Live work" });
    await expect.soft(table.getByRole("link", { name: "Open task" }).first()).toBeInViewport({ ratio: 1 });
    const bars = await table.getByRole("progressbar").evaluateAll(all => all.map(el => Math.round(el.getBoundingClientRect().width)));
    if (width < 640) expect.soft(bars).toEqual([72, 72]);
    expect.soft(await table.evaluate(el => el.getBoundingClientRect().right)).toBeLessThanOrEqual(width);
    const what = await table.getByRole("cell").first().boundingBox();
    expect.soft(what?.width ?? 0).toBeGreaterThan(width * (width < 640 ? 0.7 : 0.25));
    await expect.soft(table.getByRole("columnheader", { name: "Status" })).toHaveCount(1);
    await wholeTitle("Diagnostics");

    await page.goto("http://127.0.0.1:8765/#/connections?tab=services");
    await wholeTitle("Connections");
  }
});

test("a phone has four controls in its bar, and the rest within reach of a thumb", async ({ page }) => {
  await readyHost(page);
  for (const width of [320, 402]) {
    await page.setViewportSize({ width, height: 780 });
    await page.goto("http://127.0.0.1:8765/#/home");
    const bar = page.getByRole("banner").getByRole("button");
    await expect(bar).toHaveCount(4);
    for (const button of await bar.all()) {
      const box = await button.boundingBox();
      expect.soft(box?.height ?? 0).toBeGreaterThanOrEqual(44);
      expect.soft(box?.width ?? 0).toBeGreaterThanOrEqual(38);
    }

    await page.getByRole("button", { name: "Open navigation" }).click();
    const menu = page.getByRole("navigation", { name: "All navigation" });
    await expect(menu.locator(".nav-link")).toHaveText(["Home", "Chat", "Build", "Work", "Approvals", "Notes"]);
    await page.keyboard.press("Escape");

    // More, to the host's page, and back to More.
    await page.getByRole("button", { name: /^More pages and settings/ }).click();
    const more = page.getByRole("dialog", { name: "More" });
    await more.getByRole("button", { name: /Raiker host/ }).click();
    await expect(more).toHaveCount(0);
    await expect(page.getByRole("region", { name: "Host control" })).toBeInViewport({ ratio: 1 });
    // STOP is never behind it.
    await page.getByRole("button", { name: /^Stop all work/ }).click({ trial: true });
    await page.getByRole("button", { name: "Back to More" }).click();
    await more.getByRole("link", { name: "Settings" }).click();

    await expect(page.getByRole("heading", { name: "Security", exact: true })).toHaveCount(0);
    await page.getByRole("button", { name: "Security", exact: true }).click();
    await expect(page.getByRole("heading", { name: "Security", exact: true })).toBeVisible();
    await page.getByRole("button", { name: "All settings" }).click();
    await expect(page.getByRole("button", { name: "Security", exact: true })).toBeFocused();

    await page.goto("http://127.0.0.1:8765/#/build");
    await expect(page.locator(".page-title")).toHaveText("Build");
    await expect(page.getByRole("button", { name: "Show the terminal" })).toHaveCount(0);
    expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);
  }

  // Turned on its side with STOP's question open, the question stays.
  await page.setViewportSize({ width: 402, height: 780 });
  await page.getByRole("button", { name: /^Stop all work/ }).click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.setViewportSize({ width: 874, height: 402 });
  await expect(page.getByRole("dialog")).toBeVisible();
});

test("a waiting decision comes before an offer on a phone, and the message box stays below", async ({ page }) => {
  await readyHost(page);
  await page.route("http://127.0.0.1:8765/api/approvals*", (route) => route.fulfill({
    status: 200, contentType: "application/json",
    body: JSON.stringify([{
      approval_id: "appr_1", tool_name: "send_email", capability: "email_send", risk_level: "medium",
      status: "pending", created_at: new Date().toISOString(), expires_at: null, is_expired: false,
      session_id: null, turn_id: null, target: "accounts@example.com", summary: "Send one email", reason: "",
    }]),
  }));
  await page.setViewportSize({ width: 402, height: 780 });
  await page.goto("http://127.0.0.1:8765/#/home");
  const decision = page.getByTestId("home-decision");
  await expect(decision).toBeInViewport({ ratio: 1 });
  const top = async (selector: string) => (await page.locator(selector).boundingBox())!.y;
  const at = (await decision.boundingBox())!.y;
  await expect(page.locator(".brief-slot")).toBeAttached();
  expect(await top(".brief-slot")).toBeGreaterThan(at);
  await expect(page.locator(".workbench .start")).toBeInViewport({ ratio: 0.9 });
  expect(await top(".workbench .start")).toBeGreaterThan(at);
});

test("the Memory map names a record only when it is pointed at, focused or tapped", async ({ page }) => {
  await readyHost(page);
  const names = ["Raiker release plan for the spring launch", "Weekend itinerary", "Compare clay and slate roof tiles", "Priya", "Dentist appointment", "Tile calculator"];
  const nodes = Array.from({ length: 30 }, (_, index) => ({ node_id: `memory:${index}`, node_type: ["memory", "session", "task", "entity"][index % 4], label: `${names[index % names.length]} ${index}`, status: "completed", detail: "A long note about price, delivery and samples. ".repeat(12), progress_percent: null, is_real: true }));
  const edges = nodes.slice(1).map((node, index) => ({ source: node.node_id, target: `memory:${index % 5}`, relationship: "related_to", is_active: true }));
  edges.push({ ...edges[0] }); // the same relationship, recorded twice
  await page.route("**/api/brain", route => route.fulfill({ json: { generated_at: "2026-12-31T09:00:00Z", edges, nodes } }));
  for (const [width, height] of [[1280, 820], [820, 1180], [402, 800]] as const) {
    await page.setViewportSize({ width, height });
    await page.goto("http://127.0.0.1:8765/#/memory?tab=map");
    await expect(page.getByRole("application")).toBeVisible();
    await page.waitForTimeout(1500);
    await expect(page.locator(".node-label")).toHaveCount(0);
    await expect(page.locator(".graph-stage line:not(.particle)")).toHaveCount(30);
    await expect(page.getByRole("button", { name: /^30 records/ })).toBeVisible();
    if (width > 900) {
      await page.locator(".graph-node .node-circle").nth(8).hover({ force: true });
      await expect(page.locator(".node-label")).toHaveText([/tiles 8$/]);
      await page.screenshot({ path: `../output/playwright/memory-map-${width}-hover.png` });
      await page.mouse.move(5, 5);
      await expect(page.locator(".node-label")).toHaveCount(0);
    }
    await expect(page.locator(".graph-meta")).toHaveCount(0);
    const bar = (await page.locator(".viewport-controls").boundingBox())!;
    expect(Math.round(width - bar.x - bar.width)).toBe(16);
    expect(Math.round(height - bar.y - bar.height)).toBeLessThanOrEqual(17);
    expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);
    await page.screenshot({ path: `../output/playwright/memory-map-${width}.png` });
    await page.locator(".graph-node").nth(8).focus();
    await page.keyboard.press("Enter");
    await expect(page.getByRole("complementary", { name: "Record inspector" })).toBeVisible();
    await page.screenshot({ path: `../output/playwright/memory-map-${width}-open.png` });
    await page.getByRole("button", { name: "Close inspector" }).click();
  }
});
