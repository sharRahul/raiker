/**
 * Named toolsets and reviewing suggestions by keyboard, on a disposable host
 * started by scripts/build_recovery.py.
 *
 * A set chosen in the composer is what the turn is sent with and what the
 * conversation still has after a reload; the owner makes, edits and removes a
 * set on Permissions; and suggestions are kept, dismissed and undone by key.
 */
import { expect, test, type Page } from "@playwright/test";
import { join } from "node:path";
import { modelName } from "../src/lib/modelPresentation";
import { chooseModelForTurn, keepModelAvailable, signInAsOwner } from "./hosted-provider";

const BASE = process.env.RAIKER_RECOVERY_BASE ?? "";
const OWNER = { user: "RecoveryOwner", password: process.env.RAIKER_RECOVERY_PASSWORD ?? "" };
const SHOTS = process.env.RAIKER_RECOVERY_SHOTS ?? "";
const MODEL = (process.env.RAIKER_RECOVERY_MODELS ?? "").split(",")[1] ?? "";
const THEMES = ["light", "dark"] as const;

/** A real local model thinks before it answers; the stand-in answers at once. */
const ANSWER_MS = process.env.RAIKER_RECOVERY_OLLAMA ? 60_000 : 240_000;
test.setTimeout(ANSWER_MS * 3);

/** The page as it stands, in both themes. */
async function shots(page: Page, name: string): Promise<void> {
  if (!SHOTS) return;
  for (const theme of THEMES) {
    await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
    await page.waitForTimeout(300);
    await page.screenshot({ path: join(SHOTS, `${name}-${theme}.png`) });
  }
  await page.emulateMedia({ colorScheme: "light", reducedMotion: "reduce" });
}

/** One API call with the signed-in owner's session, as the page makes it. */
async function call(page: Page, method: string, path: string, body?: unknown): Promise<{ status: number; json: unknown }> {
  return page.evaluate(async ({ method, path, body }) => {
    const csrf = document.cookie.match(/(?:^|;\s*)raiker_csrf=([^;]*)/);
    const token = sessionStorage.getItem("raiker_token") ?? localStorage.getItem("raiker_token");
    const headers: Record<string, string> = { "Content-Type": "application/json" };
    if (csrf) headers["X-Raiker-CSRF"] = decodeURIComponent(csrf[1]);
    if (token) headers.Authorization = `Bearer ${token}`;
    const response = await fetch(path, { method, headers, credentials: "same-origin", body: body === undefined ? undefined : JSON.stringify(body) });
    return { status: response.status, json: await response.json().catch(() => null) as unknown };
  }, { method, path, body });
}

const composer = (page: Page) => page.getByRole("group", { name: "Message composer" });

async function openChat(page: Page): Promise<void> {
  const label = new RegExp([MODEL, modelName(MODEL)].map((name) => name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|"), "i");
  await page.goto(`${BASE}/#/models?tab=add&source=local`);
  const row = page.locator(".local-row").filter({ has: page.getByRole("heading", { name: "Ollama", exact: true }) }).first();
  await keepModelAvailable(page, row, MODEL);
  // A tested model is what lets a message be sent at all.
  await page.goto(`${BASE}/#/build`);
  await chooseModelForTurn(page, label, "Build composer");
  // The model's test is in the context panel, beside the model it describes.
  await page.getByRole("button", { name: /^Context for this turn/ }).click();
  const evidence = page.getByTestId("model-evidence");
  await evidence.locator("summary").click();
  await evidence.getByRole("button", { name: /^Test (this model|again)$/ }).click();
  await expect(evidence.locator("summary")).toContainText("Tools verified", { timeout: ANSWER_MS });
  await page.goto(`${BASE}/#/new-chat`);
  await chooseModelForTurn(page, label, "Message composer");
  await expect(page.getByText("Set up or check this model before sending.")).toBeHidden({ timeout: 30_000 });
}

/** Send, and return what the turn was sent with. */
async function send(page: Page, text: string): Promise<Record<string, unknown>> {
  const sent = page.waitForRequest((request) => request.method() === "POST" && request.url().includes("/api/prompts"));
  await composer(page).getByRole("textbox").fill(text);
  await composer(page).getByRole("button", { name: /^(Run|Send)$/ }).click();
  const body = (await sent).postDataJSON() as Record<string, unknown>;
  await expect(page.locator(".md-live")).toHaveCount(0, { timeout: ANSWER_MS });
  // Finished: the composer rests, and `+` is the control that stays on it.
  await expect(composer(page).getByRole("button", { name: "Add to this turn" })).toBeEnabled({ timeout: ANSWER_MS });
  return body;
}

test.beforeEach(async ({ page }) => {
  if (!BASE) throw new Error("Start this with python scripts/build_recovery.py");
  await signInAsOwner(page, BASE, OWNER);
});

test("a toolset chosen in the composer reaches the turn and stays with the conversation", async ({ page }) => {
  await openChat(page);
  await composer(page).getByRole("button", { name: "Tools", exact: true }).click();
  await expect(page.getByRole("menuitemradio", { name: "All tools" })).toHaveAttribute("aria-checked", "true");
  await shots(page, "toolset-menu");
  await page.getByRole("menuitemradio", { name: "Research" }).click();
  await expect(page.getByTestId("toolset-chip")).toContainText("Research tools only");
  expect(await send(page, "Say hello.")).toMatchObject({ toolset_id: "research" });
  await shots(page, "toolset-chat");

  // Kept by the server, so a reload shows it and a later turn need not say it.
  await page.reload();
  await expect(page.getByTestId("toolset-chip")).toContainText("Research tools only", { timeout: 30_000 });
  await page.getByRole("button", { name: "Use all tools" }).click();
  await expect(page.getByTestId("toolset-chip")).toHaveCount(0);
  expect(await send(page, "Say hello again.")).toMatchObject({ toolset_id: "all" });
});

test("the owner makes, edits and removes a toolset on Permissions", async ({ page }) => {
  await page.goto(`${BASE}/#/capabilities?category=toolsets`);
  const sets = page.getByTestId("toolsets");
  await expect(sets.getByRole("listitem")).toHaveCount(3);
  await sets.getByRole("button", { name: "Copy Research" }).click();
  const form = page.getByRole("dialog");
  await form.getByRole("textbox", { name: "Name", exact: true }).fill("Read only");
  await form.getByRole("checkbox", { checked: true }).first().uncheck();
  await shots(page, "toolset-form");
  await form.getByRole("button", { name: "Save" }).click();
  await expect(sets.getByRole("listitem")).toHaveCount(4);
  await shots(page, "toolset-list");

  await sets.getByRole("button", { name: "Edit Read only" }).click();
  await form.getByRole("textbox", { name: "Name", exact: true }).fill("Look only");
  await form.getByRole("button", { name: "Save" }).click();
  await sets.getByRole("button", { name: "Edit Look only" }).click();
  await form.getByRole("button", { name: "Remove…" }).click();
  await form.getByRole("button", { name: "Remove Look only" }).click();
  await expect(sets.getByRole("listitem")).toHaveCount(3);
});

test("suggestions are reviewed one at a time from the keyboard", async ({ page }) => {
  await openChat(page);
  await send(page, "Say hello.");
  const sessions = (await call(page, "GET", "/api/sessions")).json as { session_id: string }[];
  for (const text of ["Use tabs for indentation.", "Deploys go out on Friday.", "Lunch is at noon."]) {
    const filed = await call(page, "POST", "/api/memory/proposals", { text, session_id: sessions[0].session_id });
    expect(filed.status, JSON.stringify(filed.json)).toBe(200);
  }
  await page.goto(`${BASE}/#/memory?tab=suggestions`);
  const review = page.getByTestId("memory-review");
  await expect(review).toContainText("1 of 3", { timeout: 30_000 });
  const card = review.getByRole("group", { name: /^Suggestion / });
  const shown = async () => (await card.locator(".text").innerText()).trim();
  const first = await shown();
  await shots(page, "memory-review");

  // Outside the review a letter decides nothing.
  await page.keyboard.press("k");
  await expect(review).toContainText("1 of 3");

  await card.focus();
  await page.keyboard.press("k");
  await expect(review).toContainText("1 of 2 · 1 kept, 0 dismissed");
  await page.keyboard.press("x");
  await expect(review).toContainText("1 kept, 1 dismissed");
  await page.keyboard.press("u");
  await expect(review).toContainText("1 kept, 0 dismissed");
  await page.keyboard.press("u");
  await expect(review).toContainText("of 3");
  expect(await shown()).toBe(first);

  // While typing, the same letters are text.
  await page.keyboard.press("e");
  const field = review.getByRole("textbox", { name: "Edit suggested memory" });
  await field.fill("");
  await field.pressSequentially("kxu");
  await expect(field).toHaveValue("kxu");
  await page.keyboard.press("Escape");
  await expect(review).toContainText("of 3");

  await page.keyboard.press("s");
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("ArrowUp");
  await shots(page, "memory-review-selected");
  await review.getByRole("button", { name: /^Dismiss selected/ }).click();
  await expect(review).toContainText("of 2");
});
