/**
 * Beta-plan UX evidence. This deliberately needs no model key: the feedback
 * route and the status vocabulary must be honest before a provider is configured.
 */
import { expect, test } from "@playwright/test";
import { capture } from "./capture";
import { signInAsOwner } from "./hosted-provider";
import { LIVE_BASE as BASE } from "./live";

const SHOTS = process.env.RAIKER_LIVE_SHOTS ?? "../../output/playwright/beta-ui";

test("RT-BETA-UX-01 — feedback and standard runtime status are reachable without a top-bar badge", async ({ page }) => {
  test.setTimeout(120_000);
  await signInAsOwner(page, BASE);

  // The top bar carries no Beta badge; feedback lives in Settings → General.
  await page.goto(`${BASE}/#/home`);
  await expect(page.getByRole("button", { name: /^Notifications/ })).toBeVisible({ timeout: 30_000 });
  await expect(page.getByRole("link", { name: "Beta — send feedback" })).toHaveCount(0);
  await page.goto(`${BASE}/#/settings?tab=general#beta-feedback`);
  await expect(page.locator("#beta-feedback")).toBeVisible({ timeout: 30_000 });

  await page.goto(`${BASE}/#/settings?tab=runtime`);
  await expect(page.getByRole("heading", { name: "Runtime configuration" })).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText(/Raiker runtime/)).toContainText(/Ready|Working|Needs you|Unavailable|Failed/);
  await capture(page, `${SHOTS}/runtime-status.png`);
});
