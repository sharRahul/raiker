/**
 * RT-1230-ADD — Add model is one short step.
 *
 * A provider is chosen by name, its form is the whole step, and connecting
 * tests models until one answers. The connection is a real local server (an
 * Ollama on this computer, through its OpenAI-compatible address), so no
 * account or key is involved.
 *
 * Needs a fresh workspace: 02 is about the first model an owner connects.
 */
import { expect, test, type Page } from "@playwright/test";
import { capture } from "./capture";
import { signInAsOwner } from "./hosted-provider";
import { LIVE_BASE as BASE } from "./live";

const SHOTS = "../../output/playwright/2026-12-30-add-model";
const SERVER = process.env.RAIKER_LIVE_OWN_SERVER ?? "http://127.0.0.1:11434/v1";

test.describe.configure({ mode: "serial" });

async function openAdd(page: Page) {
  await signInAsOwner(page, BASE);
  await page.goto(`${BASE}/#/models`);
  await page.getByRole("button", { name: "Add model" }).first().click();
  const add = page.getByRole("dialog", { name: "Add model" });
  await expect(add.getByRole("searchbox", { name: "Search providers" })).toBeFocused();
  return add;
}

test("RT-1230-ADD-01 a provider is one click from its key", async ({ page }) => {
  const add = await openAdd(page);
  await expect(add.getByRole("button", { name: /^OpenRouter/ })).toBeVisible();
  await capture(page, `${SHOTS}/01-providers.png`);
  await add.getByRole("searchbox").fill("anthropic");
  await add.getByRole("button", { name: /^Anthropic/ }).click();
  const key = add.getByLabel("Anthropic API key");
  await expect(key).toBeFocused();
  await expect(add.getByRole("link", { name: /^Get an Anthropic key/ })).toBeVisible();
  await expect(add.getByRole("button", { name: "Connect", exact: true })).toBeDisabled();
  // Nothing is submitted: this only shows and hides what was typed.
  await key.fill("not-a-key");
  await add.getByRole("button", { name: "Show key" }).click();
  await expect(key).toHaveAttribute("type", "text");
  await key.fill("");
  await capture(page, `${SHOTS}/02-one-field.png`);
  await add.getByRole("button", { name: "Back" }).click();
  await expect(add.getByRole("searchbox")).toBeVisible();
});

test("RT-1230-ADD-02 the first connection ends with a working default", async ({ page }) => {
  test.setTimeout(300_000);
  const add = await openAdd(page);
  await add.getByRole("button", { name: /^Your own server/ }).click();
  const endpoint = add.getByLabel("Endpoint");
  await expect(endpoint).toBeFocused();
  await endpoint.fill(SERVER);
  await endpoint.press("Enter");
  // "Connected. Testing …" shows while it works; a local server can answer
  // before the next frame, so the unit tests hold that line.
  const ready = add.getByRole("region", { name: "Ready to use" });
  await expect(ready).toBeVisible({ timeout: 240_000 });
  await expect(ready.getByText("Default", { exact: true })).toBeVisible();
  await expect(ready.getByText("Goes to your server on this computer")).toBeVisible();
  // Choosing a default sets the last check aside; the page must not say so.
  await expect(add.getByText(/^Ready · /)).toBeVisible();
  await expect(add.getByText(/Unavailable/)).toHaveCount(0);
  await capture(page, `${SHOTS}/03-ready.png`);
  await add.getByRole("button", { name: "Done" }).click();
  await expect(add).toHaveCount(0);
  await expect(page.getByText("No default model is chosen")).toHaveCount(0);
});

test("RT-1230-ADD-03 a disconnected server opens on its form again", async ({ page }) => {
  test.setTimeout(180_000);
  await page.emulateMedia({ colorScheme: "dark" });
  await page.setViewportSize({ width: 1024, height: 768 });
  const add = await openAdd(page);
  await add.getByRole("button", { name: /^Your own server/ }).click();
  await add.getByRole("button", { name: /^More actions for/ }).click();
  await page.getByRole("menuitem", { name: "Details" }).click();
  await page.getByRole("button", { name: /^Disconnect/ }).click();
  await page.locator("dialog.confirm-dialog .actions button").last().click();
  await expect(page.locator("dialog.confirm-dialog")).toHaveCount(0);
  await page.goto("about:blank");
  await page.goto(`${BASE}/#/models?tab=add&source=custom`);
  await expect(add.getByLabel("Endpoint")).toBeVisible();
  await expect(add.getByRole("region", { name: "Ready to use" })).toHaveCount(0);
  await capture(page, `${SHOTS}/04-again-dark-1024.png`);
  // The model it had is checked again, not replaced.
  await add.getByLabel("Endpoint").fill(SERVER);
  await add.getByRole("button", { name: "Connect", exact: true }).click();
  await expect(add.getByText(/^Ready · /)).toBeVisible({ timeout: 120_000 });
  await capture(page, `${SHOTS}/05-reconnected-dark-1024.png`);
});
