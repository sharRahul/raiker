/** Raiker is updated while a page is open: every page says so and offers Reload. */
import { expect, test } from "@playwright/test";
import { signInAsOwner } from "./hosted-provider";
import { LIVE_BASE as BASE } from "./live";

test("RT-1230-STALE-01 a page whose files are gone offers Reload, Build included", async ({ page }) => {
  await signInAsOwner(page, BASE);
  await page.goto(`${BASE}/#/home`);
  await expect(page.getByRole("navigation").first()).toBeVisible();
  await page.waitForTimeout(1500);
  await page.route(/\/assets\/(Build|Design|Memory|Models|Settings|Notes)View-.*\.js/, (route) => route.fulfill({ status: 404, body: "" }));
  for (const route of ["build", "design", "memory", "models", "settings", "notes"]) {
    await page.goto(`${BASE}/#/${route}`);
    const alert = page.locator("main").getByRole("alert").filter({ hasText: "This page could not be loaded", visible: true });
    await expect(alert, route).toBeVisible();
    await expect(alert.getByRole("button", { name: "Reload" })).toBeVisible();
  }
  await page.unroute(/\/assets\/(Build|Design|Memory|Models|Settings|Notes)View-.*\.js/);
  await page.goto(`${BASE}/#/build`);
  await page.locator("main").getByRole("button", { name: "Reload" }).locator("visible=true").click();
  await expect(page.getByLabel("Describe the change", { exact: true })).toBeVisible({ timeout: 20_000 });
});
