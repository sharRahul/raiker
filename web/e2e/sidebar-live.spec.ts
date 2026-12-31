/**
 * Conversations and live work an owner sees without opening them: the sidebar's
 * pinned and recent chats, and Home's Running now, on a disposable host started
 * by scripts/build_recovery.py.
 *
 * Pinning is done for real and survives a reload. The offline models answer at
 * once, so a turn that is still running and an approval that is still waiting
 * are given by the two list routes, in the shape the host sends them.
 */
import { expect, test, type Page } from "@playwright/test";
import { join } from "node:path";
import { modelName } from "../src/lib/modelPresentation";
import { chooseModelForTurn, keepModelAvailable, signInAsOwner } from "./hosted-provider";

const BASE = process.env.RAIKER_RECOVERY_BASE ?? "";
const OWNER = { user: "RecoveryOwner", password: process.env.RAIKER_RECOVERY_PASSWORD ?? "" };
const SHOTS = process.env.RAIKER_RECOVERY_SHOTS ?? "";
const MODEL = (process.env.RAIKER_RECOVERY_MODELS ?? "").split(",")[1] ?? "";

test.setTimeout(120_000);

const shot = async (page: Page, name: string) => { if (SHOTS) await page.screenshot({ path: join(SHOTS, `${name}.png`) }); };
const sidebar = (page: Page) => page.getByRole("navigation", { name: "All navigation" });

test.beforeEach(async ({ page }) => {
  if (!BASE) throw new Error("Start this with python scripts/build_recovery.py");
  await signInAsOwner(page, BASE, OWNER);
});

test("a chat is pinned from its row, stays pinned after a reload, and is unpinned", async ({ page }) => {
  await page.goto(`${BASE}/#/models?tab=add&source=local`);
  const row = page.locator(".local-row").filter({ has: page.getByRole("heading", { name: "Ollama", exact: true }) }).first();
  await keepModelAvailable(page, row, MODEL);
  await page.goto(`${BASE}/#/new-chat`);
  const label = new RegExp([MODEL, modelName(MODEL)].map((name) => name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|"), "i");
  await chooseModelForTurn(page, label, "Message composer");
  const title = `Sidebar check ${Date.now()}`;
  await page.getByLabel("Prompt", { exact: true }).fill(title);
  await page.getByRole("button", { name: "Send", exact: true }).click();
  const recent = sidebar(page).getByRole("list", { name: "Recent chats" });
  await expect(recent.getByRole("link", { name: title })).toBeVisible({ timeout: 60_000 });

  await recent.getByRole("link", { name: title }).hover();
  await sidebar(page).getByRole("button", { name: `Pin ${title}`, exact: true }).click();
  const pinned = sidebar(page).getByRole("list", { name: "Pinned chats" });
  await expect(pinned.getByRole("link", { name: title })).toBeVisible();
  await expect(sidebar(page).getByRole("button", { name: `Unpin ${title}` })).toBeFocused();
  await page.reload();
  await expect(pinned.getByRole("link", { name: title })).toBeVisible({ timeout: 30_000 });
  await shot(page, "sidebar-pinned");
  await sidebar(page).getByRole("button", { name: `Unpin ${title}` }).press("Enter");
  await expect(pinned).toHaveCount(0);
  await expect(recent.getByRole("link", { name: title })).toBeVisible();
});

test("running and waiting conversations are named in the sidebar and on Home, in light and dark", async ({ page }) => {
  const started = new Date(Date.now() - 95_000).toISOString();
  const thread = (id: string, title: string, over: Record<string, unknown> = {}) => ({
    session_id: id, title, kind: "chat", updated_at: started, turn_count: 1, origin: "chat", project_id: null, project_name: null,
    task_id: null, task_status: null, cadence: null, next_run_at: null, waiting_on: null, pinned: false, archived: false, tags: [],
    incognito: false, live_turn: null, ...over,
  });
  const person = { principal_id: "owner", principal_type: "human", display_name: "Owner" };
  await page.route(/\/api\/work-threads(\?|$)/, (route) => route.fulfill({ json: [
    thread("live-1", "Fix the report export", { origin: "build", pinned: true, live_turn: { turn_id: "t1", started_at: started, persona: "Careful editor", model: "" } }),
    thread("live-2", "Plan a weekend in Edinburgh with a long title that has to be cut"),
    thread("live-3", "Compare two proposals"),
    thread("live-4", "Private question", { incognito: true }),
  ] }));
  await page.route(/\/api\/approvals(\?|$)/, (route) => route.request().method() === "GET" ? route.fulfill({ json: [{
    approval_id: "appr-live", action_id: "act-live", status: "pending", tool_name: "write_file", capability: "file_write_execution",
    risk_level: "medium", session_id: "live-2", turn_id: "t2", created_at: started, age_seconds: 95, requires_approval: true,
    expires_at: null, is_expired: false, proposed_by: person, approved_by: null, machine_identity: null, executes_action: true,
    critical: false, resolved_by: null, queue_position: 1, queue_total: 1, target: "notes/weekend.md", source_title: "Plan a weekend",
  }] }) : route.continue());
  for (const theme of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
    await page.goto(`${BASE}/#/home`);
    await page.reload();
    const nav = sidebar(page);
    await expect(nav.getByRole("list", { name: "Pinned chats" }).getByRole("link", { name: "Fix the report export Running" })).toBeVisible({ timeout: 30_000 });
    await expect(nav.getByRole("link", { name: /^Plan a weekend .* Waiting for approval$/ })).toBeVisible();
    await expect(nav.getByText("Private question")).toHaveCount(0);

    const live = page.getByRole("region", { name: "Running now" });
    await expect(live.getByRole("listitem")).toHaveCount(2);
    await expect(live.getByRole("listitem").first()).toContainText("Write file · notes/weekend.md");
    await expect(live.getByRole("link", { name: "Review" })).toHaveAttribute("href", "#/approvals?item=appr-live");
    await expect(live.getByRole("listitem").last()).toContainText(/Build · Careful editor\s*for \d+:\d\d/);
    await expect(live.getByRole("button", { name: "Stop" })).toBeVisible();
    await expect(live.getByRole("button", { name: /approve|allow/i })).toHaveCount(0);
    await live.scrollIntoViewIfNeeded();
    await shot(page, `sidebar-live-${theme}`);
  }
  // The icon rail has no room for titles, so it draws no chats.
  await page.setViewportSize({ width: 1100, height: 900 });
  await expect(sidebar(page).getByRole("list", { name: "Pinned chats" })).toHaveCount(0);
  await shot(page, "sidebar-live-rail");
});
