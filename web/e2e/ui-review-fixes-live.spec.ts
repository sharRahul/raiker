/**
 * RT-UIREVIEW — what a page says about safety and memory matches the runtime,
 * and two surfaces work from the keyboard. Needs a disposable host with one
 * account, named by RAIKER_LIVE_USER and RAIKER_LIVE_PASSWORD. No model.
 */
import { mkdirSync } from "node:fs";
import { expect, test, type Page } from "@playwright/test";

import { LIVE_BASE } from "./live";

const USER = process.env.RAIKER_LIVE_USER ?? "";
const PASSWORD = process.env.RAIKER_LIVE_PASSWORD ?? "";
const SHOTS = "../output/playwright/ui-review-fixes";

test.skip(USER === "" || PASSWORD === "", "needs a disposable host's account");

async function open(page: Page, route: string) {
  await page.goto(`${LIVE_BASE}/#/${route}`);
}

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

test.beforeEach(async ({ page }) => {
  mkdirSync(SHOTS, { recursive: true });
  await page.goto(LIVE_BASE);
  await page.getByLabel("Username").fill(USER);
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.keyboard.press("Enter");
  await expect(page.getByRole("navigation").first()).toBeVisible();
});

test("the mode chip agrees with Permissions about the sandbox", async ({ page }) => {
  const sandbox = await call(page, "GET", "/api/command-sandbox");
  expect(sandbox.status).toBe(200);
  const ready = sandbox.body.enforced === true;
  // First-run setup saves whichever mode was selected, so say which one this is about.
  expect((await call(page, "PUT", "/api/settings/composer-approval-mode", { approval_mode: "sandbox" })).status).toBe(200);
  await page.reload();
  for (const route of ["home", "new-chat"]) {
    await open(page, route);
    const chip = page.getByRole("button", { name: `How much Raiker does without asking: ${ready ? "Work in the sandbox" : "Ask first"}`, exact: true });
    await expect(chip).toBeVisible();
    await chip.click();
    await expect(page.getByText("The command sandbox is not set up, so Work in the sandbox asks first.")).toHaveCount(ready ? 0 : 1);
    await expect(page.getByRole("dialog", { name: "How much Raiker does without asking" })).toHaveCSS("opacity", "1");
    await page.screenshot({ path: `${SHOTS}/chip-${route}.png` });
    await page.keyboard.press("Escape");
  }
  await open(page, "permissions");
  await expect(page.locator('input[name="posture"][value="sandbox"]')).toBeEnabled({ enabled: ready });
});

test("the Memory banner follows Ask before remembering", async ({ page }) => {
  await open(page, "memory?tab=controls");
  const banner = page.getByRole("note", { name: "Memory permission posture" });
  const ask = page.getByRole("switch", { name: "Ask before remembering" });
  await expect(ask).toHaveAttribute("aria-checked", "false");
  await expect(banner).toContainText("keeps everyday facts");
  await page.screenshot({ path: `${SHOTS}/memory-off.png` });
  await ask.click();
  await expect(banner).toContainText("nothing is stored until you approve it");
  await page.screenshot({ path: `${SHOTS}/memory-on.png` });
  await ask.click();
  await expect(banner).toContainText("keeps everyday facts");
});

test("a Knowledge Map record shows keyboard focus", async ({ page }) => {
  const made = await call(page, "POST", "/api/tasks", { title: "Focus ring check", description: "Never run", draft: true });
  expect(made.status, JSON.stringify(made.body)).toBe(201);
  for (const scheme of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme: scheme });
    await open(page, "memory?tab=map");
    const node = page.locator(".graph-node").first();
    await expect(node).toBeVisible();
    await page.locator(".graph-toolbar input").first().focus();
    for (let i = 0; i < 40 && !(await page.evaluate(() => document.activeElement?.matches(".graph-node"))); i += 1) {
      await page.keyboard.press("Tab");
    }
    const focused = page.locator(".graph-node:focus-visible");
    await expect(focused).toHaveCount(1);
    await expect(focused.locator(".halo")).toHaveCSS("stroke-width", "2.5px");
    await expect(focused.locator(".halo")).toHaveCSS("opacity", "1");
    await page.screenshot({ path: `${SHOTS}/map-focus-${scheme}.png` });
  }
});

test("the manifest window holds the keyboard and closes on Escape", async ({ page }) => {
  const store = await call(page, "GET", "/api/connector-store");
  const listed = (Array.isArray(store.body) ? store.body : store.body.connectors) as { connector_id: string }[];
  const added = await call(page, "POST", `/api/connector-store/${listed[0].connector_id}/install`);
  expect(added.status, JSON.stringify(added.body)).toBeLessThan(300);
  await open(page, "connections");
  const opener = page.getByRole("button", { name: "Import manifest" });
  await opener.click();
  const dialog = page.getByRole("dialog", { name: "Import a connection manifest" });
  await expect(dialog.getByLabel("Connection")).toBeFocused();
  for (let i = 0; i < 8; i += 1) {
    await page.keyboard.press("Tab");
    expect(await dialog.evaluate((node) => node.contains(document.activeElement))).toBe(true);
  }
  await page.screenshot({ path: `${SHOTS}/manifest.png` });
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
  await expect(opener).toBeFocused();
});
