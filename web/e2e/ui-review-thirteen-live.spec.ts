/**
 * RT-UIREVIEW3 — the thirteen review findings, each checked in the running app.
 *
 * Needs a disposable, brand-new host with two local models served, the first of
 * them without tool support (`scripts/build_recovery.py --hold` gives both),
 * and RAIKER_LIVE_USER / RAIKER_LIVE_PASSWORD: the first case creates that
 * account. Run in order, with one worker.
 */
import { mkdirSync } from "node:fs";
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type BrowserContext, type Page } from "@playwright/test";

import { LIVE_BASE } from "./live";

const USER = process.env.RAIKER_LIVE_USER ?? "";
const PASSWORD = process.env.RAIKER_LIVE_PASSWORD ?? "";
const SHOTS = "../output/playwright/ui-review-thirteen";

test.skip(USER === "" || PASSWORD === "", "needs a disposable host's account");
test.describe.configure({ mode: "serial" });

let context: BrowserContext;
let page: Page;

test.beforeAll(async ({ browser }) => {
  mkdirSync(SHOTS, { recursive: true });
  context = await browser.newContext({ viewport: { width: 1440, height: 900 }, reducedMotion: "reduce" });
  page = await context.newPage();
  page.setDefaultTimeout(15_000);
});
test.afterAll(async () => context.close());

const shot = (name: string) => page.screenshot({ path: `${SHOTS}/${name}.png` });
async function open(hash: string) {
  await page.goto(`${LIVE_BASE}/${hash}`);
  await page.reload();
  await expect(page.getByRole("navigation", { name: "All navigation" })).toBeVisible();
}
async function call(method: string, path: string, body?: unknown) {
  return page.evaluate(async ([verb, url, payload]) => {
    const token = document.cookie.match(/(?:^|;\s*)raiker_csrf=([^;]*)/)?.[1] ?? "";
    const answer = await fetch(url as string, {
      method: verb as string,
      headers: { "Content-Type": "application/json", "X-Raiker-CSRF": decodeURIComponent(token) },
      body: payload === undefined ? undefined : JSON.stringify(payload),
    });
    return { status: answer.status, body: await answer.json().catch(() => null) };
  }, [method, path, body] as const);
}
/** Hold one read back, so what the page says meanwhile can be looked at. */
async function delay(path: string, ms: number) {
  await page.route((url) => url.pathname === path, async (route) => {
    await new Promise((resolve) => setTimeout(resolve, ms));
    await route.continue().catch(() => {});
  });
}

test("RT-UIREVIEW3-01 setup offers one recommendation, a model that can use tools, and the rest in place", async () => {
  await page.goto(LIVE_BASE);
  await page.getByLabel("Username").fill(USER);
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByLabel("Confirm password").fill(PASSWORD);
  await page.keyboard.press("Enter");
  const use = page.getByRole("button", { name: /^Use / }).first();
  const next = page.getByRole("button", { name: /^(Continue|Start|Get started|Not now)$/ }).first();
  await expect(use.or(next)).toBeVisible({ timeout: 45_000 });
  for (let i = 0; i < 4 && !(await use.isVisible()); i += 1) {
    await next.click();
    await expect(use.or(next)).toBeVisible();
    await page.waitForTimeout(800);
  }
  await expect(page.getByText("Recommended", { exact: true })).toHaveCount(1);
  const choose = page.getByRole("button", { name: /^Choose from \d+ models$/ });
  const [a, b] = [await use.boundingBox(), await choose.boundingBox()];
  expect(Math.abs(a!.y + a!.height / 2 - (b!.y + b!.height / 2))).toBeLessThan(1);
  await choose.click();
  const list = page.getByRole("list", { name: /^Models from/ });
  const rows = list.getByRole("listitem");
  // Works on a stand-in or a real Ollama that holds one model without tools:
  // that model comes last, says so, and is never the one offered.
  await expect(rows.last()).toContainText("Answers only");
  await expect(rows.first()).not.toContainText("Answers only");
  const offered = (await use.innerText()).replace(/^Use /, "");
  await expect(rows.filter({ hasText: offered }).first()).not.toContainText("Answers only");
  await expect(page.getByRole("button", { name: /^Decide later/ })).toBeVisible();
  await shot("01-setup-models");
  await page.evaluate(() => document.documentElement.setAttribute("data-theme", "dark"));
  await shot("01-setup-models-dark");
  await page.evaluate(() => document.documentElement.setAttribute("data-theme", "light"));
  await page.getByRole("button", { name: "Skip setup" }).click();
  await expect(page.getByRole("navigation", { name: "All navigation" })).toBeVisible();
});

test("RT-UIREVIEW3-02 a signed-in reload never shows the sign-in form", async () => {
  await page.addInitScript(() => {
    const seen = window as unknown as { formSeen: boolean };
    seen.formSeen = false;
    new MutationObserver(() => {
      if (document.getElementById("username")) seen.formSeen = true;
    }).observe(document, { childList: true, subtree: true });
  });
  await delay("/api/auth/session-state", 1_200);
  await page.goto(`${LIVE_BASE}/#/home`);
  await page.reload({ waitUntil: "commit" });
  await expect(page.getByText("Checking Raiker…")).toBeVisible();
  await shot("02-restoring");
  await expect(page.getByRole("navigation", { name: "All navigation" })).toBeVisible();
  expect(await page.evaluate(() => (window as unknown as { formSeen: boolean }).formSeen)).toBe(false);
  await page.unrouteAll();
});

test("RT-UIREVIEW3-03 Home leads with the missing model, and Send says so without a dialog", async () => {
  await open("#/home");
  const gap = page.getByRole("list", { name: "Setup Raiker still needs" });
  await expect(gap).toBeInViewport({ ratio: 1 });
  await expect(page.getByTestId("home-morning-brief")).toHaveCount(0);
  await shot("03-home-no-model");
  await page.getByRole("textbox").first().fill("Hello there");
  await page.getByRole("button", { name: /^Send/ }).first().click();
  await expect(page.getByText("Your message will send as soon as a model is ready.")).toBeVisible();
  await expect(page.getByRole("dialog", { name: "Set up a model to continue" })).toHaveCount(0);
  await shot("03-chat-no-model");
  await page.getByRole("button", { name: "Set up model" }).click();
  await expect(page.getByRole("dialog", { name: "Set up a model to continue" })).toBeVisible();
  await page.getByRole("button", { name: "Close", exact: true }).click();
  await page.getByRole("button", { name: "Don't send" }).click();
});

test("RT-UIREVIEW3-04 a chosen accent colours primary buttons in dark", async () => {
  const fills: Record<string, string> = {};
  for (const accent of ["blue", "green", "violet", "rose"]) {
    await page.evaluate((value) => {
      localStorage.setItem("raiker.accent", value);
      localStorage.setItem("raiker.theme", "dark");
    }, accent);
    await open("#/connections?tab=mcp");
    await page.evaluate(() => document.documentElement.setAttribute("data-theme", "dark"));
    const button = page.locator(".btn-primary:visible:not(:disabled)").first();
    await expect(button).toBeVisible();
    fills[accent] = await button.evaluate((node) => getComputedStyle(node).backgroundColor);
    const { violations } = await new AxeBuilder({ page }).withRules(["color-contrast"]).analyze();
    expect(violations, accent).toEqual([]);
    await shot(`04-dark-${accent}`);
  }
  expect(fills).toEqual({
    blue: "rgb(224, 182, 74)", green: "rgb(127, 207, 160)", violet: "rgb(185, 162, 240)", rose: "rgb(240, 156, 176)",
  });
  await page.evaluate(() => { localStorage.removeItem("raiker.accent"); localStorage.setItem("raiker.theme", "light"); });
});

test("RT-UIREVIEW3-05 the unset time zone names the zone turns use", async () => {
  await open("#/settings?tab=general");
  const environment = (await call("GET", "/api/environment")).body as { timezone: string; timezone_source: string };
  expect(environment.timezone_source).toBe("host");
  await expect(page.getByLabel("Time zone")).toContainText("uses this computer's zone");
  await expect(page.getByTestId("timezone-resolved")).toContainText(environment.timezone);
  await page.getByLabel("Time zone").scrollIntoViewIfNeeded();
  await shot("05-time-zone");
});

test("RT-UIREVIEW3-06 a slow read is not reported as a failed one", async () => {
  await delay("/api/approvals", 2_500);
  await open("#/observe?tab=overview");
  await expect(page.getByRole("heading", { name: "What needs attention" })).toBeVisible();
  await page.waitForTimeout(700);
  await expect(page.getByText("Pending decisions could not be read")).toHaveCount(0);
  await expect(page.locator(".checked")).toBeEmpty();
  await shot("06-checking");
  await expect(page.getByText(/^Checked/).first()).toBeVisible();
  await page.unrouteAll();
});

test("RT-UIREVIEW3-07 the collapsed logo has a name", async () => {
  await page.setViewportSize({ width: 1024, height: 768 });
  await open("#/home");
  await expect(page.getByRole("link", { name: "raiker home" })).toBeVisible();
  const { violations } = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
  expect(violations.map((rule) => rule.id)).toEqual([]);
  await page.setViewportSize({ width: 1440, height: 900 });
});

test("RT-UIREVIEW3-08 the composer and Permissions name the same modes", async () => {
  await delay("/api/settings/composer-approval-mode", 1_500);
  await open("#/new-chat");
  const chip = page.getByRole("button", { name: /How much Raiker does without asking/ });
  await expect(chip).toContainText("Checking mode…");
  await expect(chip).not.toContainText(/Standard|Checking/);
  await page.unrouteAll();
  await chip.click();
  await expect(page.getByRole("radiogroup", { name: "Mode" }).locator("strong")).toHaveText([
    "Ask first", "Accept edits", "Work in the sandbox", "Unattended",
  ]);
  await shot("08-modes");
  await open("#/permissions");
  await expect(page.getByRole("radio", { name: /^Ask first/ })).toBeVisible();
});

test("RT-UIREVIEW3-09 plain wording where internal terms stood", async () => {
  await expect(page.getByRole("button", { name: /^Turn on \d+ permissions?$/ }).first()).toBeVisible();
  await shot("09-permissions");
  await open("#/connections?tab=mcp");
  await expect(page.getByRole("link", { name: "Browse connectors" })).toHaveCount(1);
  await expect(page.locator("#main")).not.toContainText("runtime level");
  await open("#/settings?tab=advanced");
  await expect(page.getByText("Add environment")).toBeAttached();
  await expect(page.getByText("Add execution profile")).toHaveCount(0);
});

test("RT-UIREVIEW3-10 dates follow the owner's format", async () => {
  await call("POST", "/api/notes/note", { path: "Review/Dated.md", content: "---\nstatus: open\n---\n# Dated" });
  await open("#/settings?tab=general");
  await page.waitForLoadState("networkidle");
  await page.getByLabel("Dates and times").selectOption("de-DE");
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByRole("region", { name: "Unsaved settings changes" })).toHaveCount(0);
  await open("#/notes");
  await expect(page.getByRole("cell", { name: /^\d{1,2}\.\d{1,2}\.\d{4}$/ }).first()).toBeVisible();
  await shot("10-dates");
});
