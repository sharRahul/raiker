/**
 * Two stops in one conversation each report only themselves, and a readiness
 * check still on its way asks nothing of the owner. Needs a running local model.
 */
import { expect, test } from "@playwright/test";
import { signInAsOwner } from "./hosted-provider";
import { LIVE_BASE as BASE } from "./live";
import { capture } from "./capture";

const SHOTS = "../../output/playwright/stop-home";

test("a second stop in one conversation reports only itself", async ({ page }) => {
  test.setTimeout(180_000);
  await signInAsOwner(page, BASE);
  await page.setViewportSize({ width: 402, height: 750 });
  await page.goto(`${BASE}/#/new-chat`);
  for (const round of [1, 2]) {
    const box = page.locator("main textarea").first();
    await box.fill(`Count from 1 to 2000 in words, one per line. Round ${round}.`);
    // Not "Send this message again", which an earlier message carries.
    await page.getByRole("button", { name: /^Send(?! this message)/ }).last().click();
    await expect(box).toHaveValue("");
    const stop = page.getByRole("button", { name: /^Stop all work/ });
    await expect(stop).toHaveAccessibleName(/\(1 active\)/, { timeout: 40_000 });
    await stop.click();
    const dialog = page.getByRole("dialog");
    await dialog.getByRole("button", { name: "Stop all" }).click();
    await expect(dialog.getByText(/Stop applied at the safe boundary to 1 answer being written/)).toBeVisible({ timeout: 20_000 });
    await expect(dialog.getByText(/interrupt received/i)).toHaveCount(0);
    await capture(page, `${SHOTS}/stopped-${round}.png`);
    if (round === 1) {
      await dialog.getByRole("button", { name: "Close" }).click();
      await expect(stop).toHaveAccessibleName(/nothing is running/, { timeout: 40_000 });
    } else {
      await expect(page.getByText(/Retry of/)).toHaveCount(0);
      await dialog.getByRole("link", { name: "Open the audit log" }).click();
      await expect(dialog).toHaveCount(0);
      await expect(page.getByText("Interrupt received").first()).toBeVisible({ timeout: 20_000 });
      await expect(stop).toHaveAccessibleName(/nothing is running/, { timeout: 40_000 });
    }
  }
});

test("Home lists the health check only once it has failed", async ({ page }) => {
  await signInAsOwner(page, BASE);
  await page.setViewportSize({ width: 402, height: 750 });
  let fail: () => void = () => {};
  const held = new Promise<void>((resolve) => { fail = resolve; });
  await page.route("**/api/diagnostics*", async (route) => {
    await held;
    await route.fulfill({ status: 503, json: {} });
  });
  await page.goto(`${BASE}/#/approvals`);
  await page.goto(`${BASE}/#/home`);
  await page.reload();
  const rail = page.getByRole("complementary", { name: "Needs your attention" });
  await expect(rail.getByText(/Still checking Raiker itself/)).toBeVisible({ timeout: 20_000 });
  await expect(rail.getByText("Health check")).toHaveCount(0);
  await expect(rail.getByText("Nothing needs you right now.")).toHaveCount(0);
  await capture(page, `${SHOTS}/home-checking.png`);
  fail();
  await expect(rail.getByText("Health check")).toBeVisible({ timeout: 20_000 });
  await capture(page, `${SHOTS}/home-failed.png`);
});
