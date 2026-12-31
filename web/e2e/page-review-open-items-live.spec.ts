/**
 * RT-1230-OPEN — the items the 2026-12-30 page and pop-up review left open.
 *
 * Runs on any signed-in workspace; 01 needs a default model (a local 9B is
 * enough) and is skipped when there is none.
 */
import { expect, test, type Page } from "@playwright/test";
import { capture } from "./capture";
import { signInAsOwner } from "./hosted-provider";
import { LIVE_BASE as BASE } from "./live";

const SHOTS = "../../output/playwright/2026-12-30-open-items";

test.describe.configure({ mode: "serial" });

async function open(page: Page, route: string) {
  await signInAsOwner(page, BASE);
  await page.goto(`${BASE}/#/${route}`);
}
const edges = (box: { x: number; width: number } | null) => [Math.round(box!.x), Math.round(box!.x + box!.width)];

test("RT-1230-OPEN-01 a streaming answer sits over the composer, which does not repeat Working", async ({ page }) => {
  test.setTimeout(240_000);
  await open(page, "models");
  await expect(page.getByRole("region", { name: /./ }).first()).toBeVisible();
  await page.waitForTimeout(1500);
  test.skip(await page.getByText("No default model is chosen").isVisible(), "no default model");
  await page.goto(`${BASE}/#/new-chat`);
  const prompt = page.getByLabel("Prompt", { exact: true });
  await prompt.fill("In four short sentences, say why the sea has tides.");
  await prompt.press("Enter");
  const composer = page.locator("main form").first();
  // Heard by a screen reader, drawn for nobody: the conversation already says it.
  const said = composer.locator(".sr-only[role=status]").first();
  await expect(said).toHaveText(/…$/, { timeout: 60_000 });
  expect((await said.boundingBox())!.width).toBeLessThanOrEqual(1);
  await expect(composer.getByText(/^\d+:\d\d$/)).toHaveCount(0);
  await expect(page.locator(".message-bubble-raiker").last()).toBeVisible({ timeout: 150_000 });
  await expect(page.getByText(/Writing the answer/)).toHaveCount(0);
  await capture(page, `${SHOTS}/01-streaming.png`);
  expect(edges(await page.locator(".thread .turn").last().boundingBox())).toEqual(edges(await composer.boundingBox()));
  await expect(said).toHaveCount(0, { timeout: 150_000 });
});

test("RT-1230-OPEN-02 a skill keeps two buttons, and the rest are in its menu", async ({ page }) => {
  await open(page, "extensions?tab=skills");
  const card = page.locator(".card").filter({ has: page.locator(".name").getByText("mcp-builder", { exact: true }) });
  await expect(card.getByRole("button", { name: /^(Activate|Deactivate)$/ })).toBeVisible({ timeout: 30_000 });
  await expect(card.getByRole("button", { name: "Rename" })).toHaveCount(0);
  await card.getByRole("button", { name: /^More actions for/ }).click();
  await expect(page.getByRole("menuitem", { name: "Rename" })).toBeVisible();
  await expect(page.getByRole("menuitem", { name: "Download" })).toBeVisible();
  await capture(page, `${SHOTS}/02-skill-menu.png`);
  await page.keyboard.press("Escape");
  await expect(page.getByRole("menuitem")).toHaveCount(0);
});

test("RT-1230-OPEN-03 Refresh is on the left and the main action on the right", async ({ page }) => {
  await open(page, "models");
  for (const route of ["models", "diagnostics?tab=activity"]) {
    await page.goto(`${BASE}/#/${route}`);
    const refresh = page.locator("main").getByRole("button", { name: /^Refresh/ }).first();
    await expect(refresh).toBeVisible({ timeout: 30_000 });
    const main = (await page.getByTestId("responsive-page").boundingBox())!;
    expect((await refresh.boundingBox())!.x - main.x, route).toBeLessThan(main.width / 4);
  }
  await page.goto(`${BASE}/#/models`);
  const add = page.getByRole("button", { name: "Add model" }).first();
  await expect(add).toBeVisible();
  const main = (await page.getByTestId("responsive-page").boundingBox())!;
  expect((await add.boundingBox())!.x - main.x).toBeGreaterThan(main.width / 2);
});

test("RT-1230-OPEN-04 the audit log keeps who acted on two lines and wraps its type", async ({ page }) => {
  await open(page, "diagnostics?tab=activity");
  const row = page.locator("table tbody tr").first();
  await expect(row).toBeVisible({ timeout: 30_000 });
  await expect(page.getByRole("columnheader", { name: "Turn identity" })).toHaveCount(0);
  const box = page.locator(".list-card").first();
  expect(await box.evaluate((node) => node.scrollWidth - node.clientWidth)).toBeLessThanOrEqual(1);
  await capture(page, `${SHOTS}/04-audit-log.png`);
});

test("RT-1230-OPEN-05 the pages read at 1024 px in dark", async ({ page }) => {
  await page.emulateMedia({ colorScheme: "dark" });
  await page.setViewportSize({ width: 1024, height: 768 });
  await open(page, "home");
  for (const [index, route] of ["models", "extensions?tab=skills", "settings?tab=advanced"].entries()) {
    await page.goto(`${BASE}/#/${route}`);
    await expect(page.locator("main#main")).toBeVisible();
    await page.waitForTimeout(1200);
    expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth), route).toBeLessThanOrEqual(0);
    await capture(page, `${SHOTS}/05-${index}-dark-1024.png`);
  }
});
