/**
 * Every page at phone and tablet sizes, upright and sideways: nothing wider
 * than the window, and nothing cut off that cannot be scrolled to.
 */
import { expect, test } from "@playwright/test";
import { signInAsOwner } from "./hosted-provider";
import { LIVE_BASE as BASE } from "./live";
import { capture } from "./capture";

const SHOTS = "../../output/playwright/phone-tablet";
const SIZES = [
  { name: "iphone-upright", width: 402, height: 750 },
  { name: "iphone-sideways", width: 750, height: 380 },
  { name: "ipad-upright", width: 820, height: 1100 },
  { name: "ipad-sideways", width: 1180, height: 740 },
];
const ROUTES = [
  "home", "new-chat", "build", "design", "design?view=documents",
  "work?tab=threads", "work?tab=goals", "work?tab=tasks", "work?tab=projects", "work?tab=library",
  "memory", "memory?tab=map", "memory?tab=sources", "memory?tab=controls", "notes",
  "models", "approvals", "capabilities",
  "connections?tab=services", "connections?tab=channels", "connections?tab=advanced&kind=mcp", "connections?tab=advanced&kind=skills",
  "diagnostics?tab=overview", "diagnostics?tab=activity", "diagnostics?tab=work",
  ...["general", "account", "personalisation", "notification", "privacy", "security", "voice", "web-access", "backups", "execution-profiles", "advanced"].map((tab) => `settings?tab=${tab}`),
];

for (const size of SIZES) {
  test(`the sign-in page fits ${size.name}, with its status in sight`, async ({ page }) => {
    await page.setViewportSize({ width: size.width, height: size.height });
    await page.goto(BASE);
    const status = page.locator(".status-bar");
    await expect(status).toContainText("Runtime operational");
    // Whole and inside the window, with the page itself not scrolling.
    await expect(status).toBeInViewport({ ratio: 1 });
    await expect(page.getByLabel("Username")).toBeInViewport({ ratio: 1 });
    await expect(page.locator(".hero-sub")).toBeInViewport({ ratio: 1 });
    expect(await page.evaluate(() => document.documentElement.scrollHeight - innerHeight)).toBeLessThanOrEqual(0);
    // Everything under the fold is reached by scrolling the form.
    await page.locator("#privacy-note").scrollIntoViewIfNeeded();
    await expect(page.locator("#privacy-note")).toBeInViewport({ ratio: 1 });
    await expect(status).toBeInViewport({ ratio: 1 });
    await capture(page, `${SHOTS}/signin-${size.name}.png`);
  });

  test(`every page fits ${size.name}`, async ({ page }) => {
    test.setTimeout(300_000);
    await page.setViewportSize({ width: 1280, height: 900 });
    await signInAsOwner(page, BASE);
    await page.setViewportSize(size);
    for (const route of ROUTES) {
      await page.goto(`${BASE}/#/${route}`);
      await expect(page.locator("main")).toBeVisible();
      // A page still loading proves nothing about the page, and the loading line
      // itself takes a moment to appear: it has to stay away.
      const loading = page.locator("main").getByText(/^(Opening this page|Loading|Reading|(Still )?[Cc]hecking)\b.*(…|\.\.\.)$/).filter({ visible: true });
      let quiet = 0;
      await expect.poll(async () => (quiet = (await loading.count()) === 0 ? quiet + 1 : 0), { intervals: [250], timeout: 30_000 }).toBeGreaterThanOrEqual(5);
      const spill = await page.evaluate(() => {
        const edge = window.innerWidth + 1;
        const out: string[] = [];
        for (const el of document.querySelectorAll<HTMLElement>(".topbar *, main, main *")) {
          const box = el.getBoundingClientRect();
          if (box.width === 0 || box.height === 0 || (box.right <= edge && box.left >= -1)) continue;
          if (el.closest(".sr-only, svg, [aria-hidden='true']") || !el.checkVisibility()) continue;
          // Reached by scrolling its own strip, table or map: that is the design.
          let scroller = el.parentElement;
          while (scroller && scroller.tagName !== "MAIN" && !(/(auto|scroll|hidden|clip)/.test(getComputedStyle(scroller).overflowX))) scroller = scroller.parentElement;
          if (scroller && scroller.tagName !== "MAIN") continue;
          if (el.parentElement && el.parentElement.getBoundingClientRect().right > edge && out.length > 0) continue;
          out.push(`${el.tagName.toLowerCase()}.${String(el.className).split(" ").slice(0, 3).join(".")} ${Math.round(box.left)}-${Math.round(box.right)}`);
        }
        return out.slice(0, 4);
      });
      expect.soft(spill, `${size.name} ${route}`).toEqual([]);
      // The bar clips what does not fit, so its controls are asked for by place.
      const cut = await page.evaluate(() =>
        [...document.querySelectorAll<HTMLElement>("header.topbar button")]
          .filter((el) => el.checkVisibility() && el.getBoundingClientRect().right > window.innerWidth)
          .map((el) => el.getAttribute("aria-label") ?? el.textContent),
      );
      expect.soft(cut, `${size.name} ${route} top bar`).toEqual([]);
      await capture(page, `${SHOTS}/${size.name}-${route.replace(/[^a-z-]+/g, "-")}.png`);
    }
  });
}
