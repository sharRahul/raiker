/**
 * RT-UIREVIEW2 — the interface with work in it: a real local-model turn that
 * streams and asks, then every destination with data at full size and at 200%
 * zoom, and the Help column beside the page.
 *
 * Needs a disposable host, RAIKER_LIVE_USER / RAIKER_LIVE_PASSWORD for its
 * account, RAIKER_LIVE_LOCAL_PROVIDER and RAIKER_LIVE_LOCAL_MODEL. Run the
 * "work" and "asks" cases first; the others read what they leave behind.
 */
import { mkdirSync } from "node:fs";
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

import { VISUAL_DESTINATIONS } from "./destinations";
import { HAS_LIVE_MODEL, LIVE_BASE, sendTurn, useLocalModel } from "./live";

const USER = process.env.RAIKER_LIVE_USER ?? "";
const PASSWORD = process.env.RAIKER_LIVE_PASSWORD ?? "";
const SHOTS = "../output/playwright/ui-review-followup";

test.skip(USER === "" || PASSWORD === "", "needs a disposable host's account");

async function call(page: Page, method: string, path: string, body?: unknown) {
  return page.evaluate(
    async ([verb, url, payload]) => {
      const token = document.cookie.match(/(?:^|;\s*)raiker_csrf=([^;]*)/)?.[1] ?? "";
      const answer = await fetch(url as string, {
        method: verb as string,
        headers: { "Content-Type": "application/json", "X-Raiker-CSRF": decodeURIComponent(token) },
        body: payload === undefined ? undefined : JSON.stringify(payload),
      });
      return { status: answer.status, body: await answer.json().catch(() => null) };
    },
    [method, path, body] as const,
  );
}

async function settle(page: Page) {
  await page.evaluate(() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done))));
  await page.waitForTimeout(450);
  await expect(page.getByText("Opening this page")).toHaveCount(0);
}

async function serious(page: Page): Promise<string[]> {
  const { violations } = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa", "best-practice"]).analyze();
  return violations.flatMap((rule) => rule.nodes.slice(0, 3).map((node) => `${rule.id} [${rule.impact}] ${node.target.join(" ")}`));
}

test.beforeEach(async ({ page }) => {
  mkdirSync(SHOTS, { recursive: true });
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto(LIVE_BASE);
  await page.getByLabel("Username").fill(USER);
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.keyboard.press("Enter");
  await expect(page.getByRole("navigation").first()).toBeVisible();
});

test("work: a local model streams a formatted answer", async ({ page }) => {
  test.skip(!HAS_LIVE_MODEL, "needs a local model");
  test.setTimeout(600_000);
  for (let i = 1; i <= 12; i += 1) {
    await call(page, "POST", "/api/notes/note", { path: `Review/Quarterly planning note number ${i}.md`, content: `# Note ${i}\n\nLinks to [[Quarterly planning note number ${(i % 12) + 1}]] and [[Quarterly planning note number 1]]. #plan` });
    await call(page, "POST", "/api/tasks", { title: `Prepare the weekly report, part ${i}`, description: "Draft only.", draft: true });
  }
  // A new workspace refuses file changes until the owner turns them on.
  for (const capability of ["file_write_execution", "approval_execution_relay"]) {
    await call(page, "POST", `/api/capability-gates/${capability}/threat-ack`, { reason: "live review" });
    const on = await call(page, "POST", `/api/capability-gates/${capability}/set`, {
      target_state: "enabled_runtime", reason: "live review", confirmation_token: "CONFIRM",
    });
    expect(on.status, JSON.stringify(on.body)).toBe(200);
  }
  await useLocalModel(page);
  await sendTurn(page, "List five planets as a Markdown table with their diameter, then add a short Python function that doubles a number. Use no tools.");
  const answer = page.locator(".message-bubble-raiker").last();
  await expect(answer).not.toBeEmpty({ timeout: 180_000 });
  await page.screenshot({ path: `${SHOTS}/streaming.png` });
  const during = await serious(page);
  await expect(page.locator(".md-live")).toHaveCount(0, { timeout: 180_000 });
  await expect(page.getByRole("button", { name: "Send", exact: true })).toBeVisible({ timeout: 180_000 });
  await page.screenshot({ path: `${SHOTS}/answered.png` });
  const after = await serious(page);

  const sessionId = new URL(page.url()).hash.match(/session=([^&]+)/)?.[1];
  for (const text of ["The release review is on Thursday mornings.", "Reports use British spelling.", "The staging region is eu-west-2."]) {
    await call(page, "POST", "/api/memory/proposals", { text, session_id: sessionId });
  }
  expect({ during, after }).toEqual({ during: [], after: [] });
});

test("asks: a write stops for a decision and reads clearly while it waits", async ({ page }) => {
  test.skip(!HAS_LIVE_MODEL, "needs a local model");
  test.setTimeout(420_000);
  await useLocalModel(page);
  // In the sandbox a write needs no decision, so this asks for every change.
  await page.getByRole("button", { name: /^How much Raiker does without asking:/ }).click();
  await page.getByRole("radio", { name: /Ask first/ }).click();
  await expect(page.getByRole("button", { name: /without asking: Ask first/ })).toBeVisible();
  await sendTurn(page, "Use write_file once to create review-demo.txt containing exactly: Synthetic approval review. Do nothing else.");
  await expect(page.getByRole("button", { name: /^Yes, (just this once|with the parts I kept|save it)/ }).first()).toBeVisible({ timeout: 240_000 });
  await settle(page);
  await page.screenshot({ path: `${SHOTS}/approval.png` });
  const asking = await serious(page);
  const announced = await page.locator('[aria-live], [role="status"], [role="alert"]').allInnerTexts();
  expect(announced.join(" "), "the wait is announced to a screen reader").toMatch(/approv|decision|waiting/i);
  await page.goto(`${LIVE_BASE}/#/approvals`);
  await settle(page);
  await page.screenshot({ path: `${SHOTS}/approvals-page.png` });
  asking.push(...(await serious(page)));
  expect(asking).toEqual([]);
});

for (const half of [0, 1]) {
  const destinations = VISUAL_DESTINATIONS.filter((_, index) => index % 2 === half);
  for (const colorScheme of ["light", "dark"] as const) test(`pages ${half + 1} ${colorScheme}: no accessibility violation with data`, async ({ page }) => {
    test.setTimeout(240_000);
    await page.emulateMedia({ colorScheme, reducedMotion: "reduce" });
    await page.setViewportSize({ width: 1440, height: 1000 });
    const found: string[] = [];
    for (const place of destinations) {
      await page.goto(`${LIVE_BASE}/#/${place.route}`);
      await settle(page);
      if (colorScheme === "dark") await page.screenshot({ path: `${SHOTS}/dark-${place.name}.png` });
      found.push(...(await serious(page)).map((line) => `${place.name}: ${line}`));
    }
    expect(found).toEqual([]);
  });

  test(`zoom ${half + 1}: every page fits at 200% zoom`, async ({ page }) => {
    test.setTimeout(240_000);
    const wide: string[] = [];
    for (const width of [720, 640]) {
      await page.setViewportSize({ width, height: 500 });
      for (const place of destinations) {
        await page.goto(`${LIVE_BASE}/#/${place.route}`);
        await settle(page);
        const over = await page.evaluate(() => {
          const root = document.documentElement;
          const main = document.querySelector("#main")!;
          const spill = [...document.querySelectorAll("header.topbar *")].some((node) => node.getBoundingClientRect().right > innerWidth + 1);
          return { root: root.scrollWidth - root.clientWidth, main: main.scrollWidth - main.clientWidth, spill };
        });
        if (over.root > 0 || over.main > 0 || over.spill) wide.push(`${place.name}@${width}: ${JSON.stringify(over)}`);
        if (width === 720) await page.screenshot({ path: `${SHOTS}/zoom-${place.name}.png` });
      }
    }
    expect(wide).toEqual([]);
  });
}

test("help stands beside the page and closes where it would cover it", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  for (const route of ["new-chat", "capabilities"]) {
    await page.goto(`${LIVE_BASE}/#/${route}`);
    if (!(await page.getByRole("complementary", { name: "Help" }).isVisible())) await page.getByRole("button", { name: "Help", exact: true }).click();
    const panel = page.getByRole("complementary", { name: "Help" });
    await expect(panel).toBeVisible();
    await settle(page);
    const covered = await page.evaluate(() => {
      const edge = document.querySelector(".help-panel")!.getBoundingClientRect().left;
      return [...document.querySelectorAll("#main button, #main a, #main textarea")]
        .filter((node) => node.checkVisibility() && node.getBoundingClientRect().right > edge + 1)
        .map((node) => node.textContent?.trim() || node.getAttribute("aria-label"));
    });
    expect(covered).toEqual([]);
    await page.screenshot({ path: `${SHOTS}/help-${route}.png` });
  }
  await page.setViewportSize({ width: 1100, height: 900 });
  await expect(page.getByRole("complementary", { name: "Help" })).toBeVisible();
  await page.goto(`${LIVE_BASE}/#/work`);
  await expect(page.getByRole("complementary", { name: "Help" })).toHaveCount(0);
});
