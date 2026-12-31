/**
 * Linking Signal from the Channels page, on a disposable host started by
 * scripts/build_recovery.py with a stand-in signal-cli: a code is shown, the
 * "phone" scans it, and the number can be used and removed.
 */
import { expect, test, type Page } from "@playwright/test";
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { signInAsOwner } from "./hosted-provider";

const BASE = process.env.RAIKER_RECOVERY_BASE ?? "";
const OWNER = { user: "RecoveryOwner", password: process.env.RAIKER_RECOVERY_PASSWORD ?? "" };
const SIGNAL = process.env.RAIKER_RECOVERY_SIGNAL ?? "";
const SHOTS = process.env.RAIKER_RECOVERY_SHOTS ?? "";
const NUMBER = "+15559990000";
const shot = async (page: Page, name: string) => { if (SHOTS) await page.screenshot({ path: join(SHOTS, `${name}.png`) }); };

test.setTimeout(90_000);

test("Signal is linked by scanning a code, paired, and removed", async ({ page }) => {
  if (!BASE) throw new Error("Start this with python scripts/build_recovery.py");
  await signInAsOwner(page, BASE, OWNER);
  await page.goto(`${BASE}/#/messaging`);
  await page.getByRole("button", { name: "Add channel", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: "Add channel" });
  await dialog.getByText("Signal", { exact: true }).first().click();
  const setup = dialog.getByTestId("signal-setup");
  await setup.getByRole("button", { name: "Link Signal" }).click();
  const code = setup.getByRole("img", { name: "Signal linking code" });
  await expect(code).toBeVisible({ timeout: 15_000 });
  await code.scrollIntoViewIfNeeded();
  // Drawn, not only present.
  const drawn = await code.locator("path").evaluate((path) => ({
    runs: (path.getAttribute("d") ?? "").split("z").length - 1, fill: getComputedStyle(path).fill, box: path.getBoundingClientRect().width,
  }));
  expect(drawn).toEqual({ runs: expect.any(Number), fill: "rgb(0, 0, 0)", box: expect.any(Number) });
  expect(drawn.runs).toBeGreaterThan(200);
  expect(drawn.box).toBeGreaterThan(100);
  await shot(page, "signal-code-light");
  await page.emulateMedia({ colorScheme: "dark" });
  await shot(page, "signal-code-dark");
  await page.emulateMedia({ colorScheme: "light" });

  // Withdrawing and asking again gives a code that still works.
  await setup.getByRole("button", { name: "Cancel" }).click();
  await expect(code).toBeHidden();
  await setup.getByRole("button", { name: "Link Signal" }).click();
  await expect(code).toBeVisible({ timeout: 15_000 });
  writeFileSync(join(SIGNAL, "scanned"), "");
  await expect(setup.getByText(NUMBER)).toBeVisible({ timeout: 15_000 });
  await expect(setup.getByText("signal-cli is running.")).toBeVisible({ timeout: 20_000 });
  await expect(code).toBeHidden();
  await shot(page, "signal-linked");

  await dialog.getByLabel("Allowed senders").fill(NUMBER);
  await dialog.getByRole("button", { name: "Pair", exact: true }).click();
  await expect(dialog).toBeHidden({ timeout: 15_000 });
  await expect(page.locator(".channel-title")).toHaveText("Signal");
  await shot(page, "signal-paired");
  await page.getByTestId("signal-setup").getByRole("button", { name: "Stop using this number" }).click();
  await expect(page.getByTestId("signal-setup").getByRole("button", { name: "Link Signal" })).toBeVisible({ timeout: 15_000 });
  // Letting go of the number leaves the channel paired; Unpair removes it, and
  // Signal can then be added again.
  await page.getByRole("button", { name: "Unpair", exact: true }).click();
  await expect(page.locator(".channel-title")).toBeHidden({ timeout: 15_000 });
  await page.getByRole("button", { name: "Add channel" }).click();
  await expect(page.getByRole("dialog", { name: "Add channel" }).getByRole("button", { name: /^Signal/ })).toBeVisible();
  const calls = readFileSync(join(SIGNAL, "calls.jsonl"), "utf8");
  expect(calls).toContain("--http");
  expect(existsSync(join(SIGNAL, "sent.jsonl"))).toBe(false);
});
