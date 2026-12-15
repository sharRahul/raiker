/**
 * Review 2026-12-15 — older turns stay reachable in Sessions and Build, against
 * a running host whose workspace holds one sixty-turn conversation (more than
 * the fifty-turn first page):
 *
 *   raiker-web --workspace <ws> --port 8765 --no-browser
 *
 * Live cases (docs/architecture/WEB_APP_LIVE_TEST.md): RT-PAGING-01, RT-PAGING-02.
 */
import { join } from "node:path";

import { expect, test } from "@playwright/test";

import { capturePath } from "./capture";
import { dismissFirstRunModelSetup, signInAsOwner } from "./hosted-provider";
import { LIVE_BASE as BASE } from "./live";

const SHOTS = join(import.meta.dirname, "..", "..", "docs", "plans", "screenshots", "working");

test("RT-PAGING-01 — A conversation's record counts every turn and shows the earlier ones", async ({ page }) => {
  test.setTimeout(180_000);
  await page.setViewportSize({ width: 1440, height: 1000 });
  await signInAsOwner(page, BASE);
  await dismissFirstRunModelSetup(page).catch(() => undefined);
  // A conversation's record: Work › its session.
  await page.goto(`${BASE}/#/work?session=sess_paging_live`);
  await expect(page.getByText(/· 60 turns/)).toBeVisible({ timeout: 60_000 });
  await expect(page.getByText("Question number 9", { exact: true })).toHaveCount(0);
  await page.getByRole("button", { name: "Show earlier turns" }).click();
  await expect(page.getByText("Question number 0", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Show earlier turns" })).toHaveCount(0);
  await page.screenshot({ path: capturePath(join(SHOTS, "rt-paging-01-sessions.png")) });
});

test("RT-PAGING-02 — Build pages back to turns the first page did not load", async ({ page }) => {
  test.setTimeout(180_000);
  await page.setViewportSize({ width: 1440, height: 1000 });
  await signInAsOwner(page, BASE);
  await dismissFirstRunModelSetup(page).catch(() => undefined);
  await page.goto(`${BASE}/#/build?session=sess_paging_live`);
  await expect(page.getByText("Answer number 59").first()).toBeVisible({ timeout: 60_000 });
  const earlier = page.getByRole("button", { name: "Show earlier turns" });
  await earlier.scrollIntoViewIfNeeded();
  await earlier.click();
  await expect(page.getByText("Question number 0", { exact: true }).first()).toBeAttached();
  await page.getByText("Question number 0", { exact: true }).first().scrollIntoViewIfNeeded();
  await page.screenshot({ path: capturePath(join(SHOTS, "rt-paging-02-build.png")) });
});
