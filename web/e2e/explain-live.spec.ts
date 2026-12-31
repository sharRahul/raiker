/**
 * RT-1230-TEXT-01 — explanations wait behind ⓘ at every window size, and open from it.
 * Home shows one only with a chat to brief from, so use a host that has a chat.
 */
import { expect, test } from "@playwright/test";
import { capture } from "./capture";
import { signInAsOwner } from "./hosted-provider";
import { LIVE_BASE as BASE } from "./live";

const SHOTS = "../../output/playwright/explain";
const PAGES = ["home", "memory", "memory?tab=controls", "connections?tab=advanced&kind=skills", "connections?tab=channels", "settings?tab=general", "settings?tab=personalisation", "settings?tab=notification", "settings?tab=web-access", "settings?tab=privacy", "settings?tab=execution-profiles"];

for (const size of [{ name: "desktop", width: 1440, height: 900 }, { name: "ipad", width: 820, height: 1100 }, { name: "iphone", width: 402, height: 750 }]) {
  test(`RT-1230-TEXT-01 explanations fold behind their button, ${size.name}`, async ({ page }) => {
    test.setTimeout(120_000);
    await page.setViewportSize({ width: 1280, height: 900 });
    await signInAsOwner(page, BASE);
    await page.setViewportSize(size);
    for (const route of PAGES) {
      await page.goto(`${BASE}/#/${route}`);
      const button = page.locator("main .explain-toggle").locator("visible=true").first();
      await expect(button, route).toBeVisible({ timeout: 15_000 });
      await page.waitForTimeout(400);
      await capture(page, `${SHOTS}/${size.name}-${route.replace(/\W+/g, "-")}.png`);
      const first = page.locator(`[id="${(await button.getAttribute("aria-controls"))!.split(" ")[0]}"]`);
      await expect(first).toBeHidden();
      await button.click();
      await expect(first, route).toBeVisible();
      await button.click();
      await expect(first).toBeHidden();
    }
  });
}
