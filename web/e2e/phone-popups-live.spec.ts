/**
 * Every dropdown, menu, panel and dialog a page offers, opened one at a time at
 * phone and tablet sizes: it stays inside the window, or scrolls inside itself.
 */
import { expect, test } from "@playwright/test";
import { capture } from "./capture";
import { signInAsOwner } from "./hosted-provider";
import { LIVE_BASE as BASE, openComposer } from "./live";

const SHOTS = "../../output/playwright/phone-popups";
const SIZES = [
  { name: "iphone-upright", width: 402, height: 700 },
  { name: "iphone-sideways", width: 750, height: 330 },
  { name: "ipad-upright", width: 820, height: 1100 },
  { name: "ipad-sideways", width: 1180, height: 740 },
];
const ROUTES = ["home", "new-chat", "build", "design", "design?view=documents", "work?tab=threads", "work?tab=goals", "work?tab=tasks", "work?tab=projects", "memory", "memory?tab=map", "models", "capabilities", "connections?tab=services", "connections?tab=channels", "diagnostics?tab=activity", "settings?tab=security"];
const POPUPS = "[role=menu], [role=dialog], [role=listbox], [popover]:popover-open, .topbar .panel, .popover-enter";

for (const size of SIZES) {
  test(`every pop-up fits ${size.name}`, async ({ page }) => {
    test.setTimeout(300_000);
    await page.setViewportSize({ width: 1280, height: 900 });
    await signInAsOwner(page, BASE);
    await page.setViewportSize(size);
    let opened = 0;
    for (const [index, route] of ROUTES.entries()) {
      const load = async () => {
        await page.goto("about:blank");
        await page.goto(`${BASE}/#/${route}`);
        await expect(page.locator("main")).toBeVisible();
        await page.waitForTimeout(500);
        await expect(page.getByRole("button", { name: /Reading models/ })).toHaveCount(0, { timeout: 20_000 });
        if (["home", "new-chat", "build", "design", "work?tab=tasks"].includes(route)) await openComposer(page);
        await expect(page.getByRole("button", { name: /Reading models/ })).toHaveCount(0, { timeout: 20_000 });
      };
      await load();
      // The bar is the same on every page, so its own panels are opened once.
      const scope = index === 0 ? "header.topbar, main" : "main";
      const names = await page.locator(scope).locator("button[aria-haspopup], button[aria-expanded]").evaluateAll((all) => [
        ...new Set((all as HTMLButtonElement[]).filter((el) => el.checkVisibility() && !el.disabled).map((el) => el.getAttribute("aria-label") ?? el.textContent?.trim() ?? "")),
      ]);
      for (const name of names.filter(Boolean)) {
        const button = page.locator(scope).getByRole("button", { name, exact: true }).first();
        if (!(await button.isVisible().catch(() => false))) await load();
        // Reading the notifications renames their button, and so on: nothing left to press.
        if (!(await button.isVisible().catch(() => false))) continue;
        const inPage = await button.evaluate((el) => el.closest("main") !== null, null, { timeout: 1_000 }).catch(() => false);
        // A dimmed Dictate still answers: it opens its setup.
        const dimmed = (await button.getAttribute("aria-disabled", { timeout: 1_000 }).catch(() => null)) === "true";
        await button.click({ timeout: 4_000, force: dimmed }).catch(() => expect.soft("could not be pressed", `${size.name} ${route}: "${name}"`).toBe(""));
        await page.waitForTimeout(350);
        const found = await page.locator(POPUPS).evaluateAll((all) =>
          all.filter((el) => el.checkVisibility()).map((el) => {
            const box = el.getBoundingClientRect();
            return { left: Math.round(box.left), top: Math.round(box.top), right: Math.round(box.right), bottom: Math.round(box.bottom) };
          }).filter((box) => box.right - box.left > 40),
        );
        if (found.length > 0) opened += 1;
        // A page's own pop-up also stays out from behind the bar above it.
        const top = inPage && (await page.locator("dialog[open], [aria-modal=true]").count()) === 0
          ? await page.locator("header.topbar").evaluate((bar) => Math.round(bar.getBoundingClientRect().bottom))
          : 0;
        const out = found.filter((box) => box.left < 0 || box.top < top || box.right > size.width + 1 || box.bottom > size.height + 1);
        expect.soft(out, `${size.name} ${route}: "${name}"`).toEqual([]);
        if (out.length > 0 || route === "home") await capture(page, `${SHOTS}/${size.name}-${`${route}-${name}`.replace(/[^A-Za-z]+/g, "-").slice(0, 60)}.png`);
        await page.keyboard.press("Escape");
        await page.waitForTimeout(150);
        if (await page.locator("dialog[open], [aria-modal=true]").first().isVisible().catch(() => false)) await load();
      }
    }
    expect(opened).toBeGreaterThan(10);
  });
}

for (const size of SIZES) {
  test(`a long folder path leaves Close and Use in reach at ${size.name}`, async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 900 });
    await signInAsOwner(page, BASE);
    await page.setViewportSize(size);
    await page.goto(`${BASE}/#/build`);
    // Named after whichever folder is picked, so found by what it is.
    await page.locator(".repo-button").click();
    await page.getByRole("button", { name: "Browse…" }).click();
    const dialog = page.getByRole("dialog", { name: "Choose a folder in the workspace" });
    await expect(dialog.locator(".here")).toContainText("/");
    // Whatever this workspace is called, measure against a path that cannot fit.
    await dialog.locator(".here, .picked").evaluateAll((all) => {
      for (const el of all) el.textContent = `/${"a-long-folder-name/".repeat(12)}last`;
    });
    const frame = (await dialog.boundingBox())!;
    for (const name of ["Close", "Use"]) {
      const box = (await dialog.getByRole("button", { name, exact: true }).boundingBox())!;
      expect(box.x, `${name} starts inside`).toBeGreaterThanOrEqual(frame.x);
      expect(box.x + box.width, `${name} ends inside`).toBeLessThanOrEqual(frame.x + frame.width);
    }
    await capture(page, `${SHOTS}/${size.name}-folder-picker.png`);
  });
}
