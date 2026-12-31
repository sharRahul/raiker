/**
 * RT-FEEL — how the interface answers a hand: presses, drags, scrolling, the
 * rail, menus, and the system's contrast and transparency settings. Needs a
 * disposable host with one account, named by RAIKER_LIVE_USER and
 * RAIKER_LIVE_PASSWORD. The last case also needs a local model.
 */
import { mkdirSync } from "node:fs";
import { expect, test, type Page } from "@playwright/test";

import { dismissFirstRunModelSetup, signInAsOwner } from "./hosted-provider";
import { HAS_LIVE_MODEL, LIVE_BASE, sendTurn, useLocalModel } from "./live";

const SHOTS = "../output/playwright/feel";
test.skip(!process.env.RAIKER_LIVE_USER || !process.env.RAIKER_LIVE_PASSWORD, "needs a disposable host's account");
test.beforeAll(() => mkdirSync(SHOTS, { recursive: true }));
test.beforeEach(async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await signInAsOwner(page, LIVE_BASE);
  await dismissFirstRunModelSetup(page);
});

async function open(page: Page, route: string) {
  await page.goto(`${LIVE_BASE}/#/${route}`);
  await page.waitForTimeout(900);
}

for (const theme of ["light", "dark"] as const) {
  test(`every control answers the press (${theme})`, async ({ page }) => {
    test.setTimeout(120_000);
    await page.emulateMedia({ colorScheme: theme });
    const silent: string[] = [];
    for (const route of ["home", "tasks", "capabilities", "connections"]) {
      await open(page, route);
      for (const control of await page.locator("button:visible:enabled:not([aria-disabled=true]), a.nav-link:visible, [role=tab]:visible").all()) {
        const box = await control.boundingBox();
        if (!box || box.y < 0 || box.y + box.height > 890) continue;
        await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
        await page.mouse.down();
        const look = await control.evaluate((node) => ({ pressed: node.matches(":active"), filter: getComputedStyle(node).filter }));
        await page.mouse.move(720, 899);
        await page.mouse.up();
        if (look.pressed && look.filter === "none") silent.push(`${route}: ${(await control.innerText()).slice(0, 30)}`);
      }
    }
    expect(silent).toEqual([]);
  });
}

test("the map opens in view, moves with the hand and zooms on a pinch", async ({ page }) => {
  test.setTimeout(90_000);
  // A new workspace has nothing to draw: give it a few records.
  const made = await page.evaluate(async () => {
    const token = document.cookie.match(/(?:^|;\s*)raiker_csrf=([^;]*)/)?.[1] ?? "";
    const statuses: number[] = [];
    for (let i = 1; i <= 12; i += 1) {
      const answer = await fetch("/api/tasks", {
        method: "POST", credentials: "same-origin",
        headers: { "Content-Type": "application/json", "X-Raiker-CSRF": decodeURIComponent(token) },
        body: JSON.stringify({ title: `Map record ${i}`, description: "Draft only.", draft: true }),
      });
      statuses.push(answer.status);
    }
    return statuses;
  });
  expect(new Set(made)).toEqual(new Set([201]));
  await open(page, "memory?tab=map");
  await expect(page.locator(".graph-node").nth(5)).toBeVisible({ timeout: 20_000 });
  const map = page.locator(".graph-workspace");
  await expect(map).toBeVisible();
  const view = () => page.locator(".graph-stage > g").evaluate((node) => {
    const [, x, y, k] = /translate\(([-\d.]+),([-\d.]+)\) scale\(([\d.]+)\)/.exec(node.getAttribute("transform")!)!;
    return { x: +x, y: +y, k: +k };
  });
  const inside = () => page.evaluate(() => {
    const frame = document.querySelector(".graph-workspace")!.getBoundingClientRect();
    return [...document.querySelectorAll(".graph-node .node-circle")].every((node) => {
      const box = node.getBoundingClientRect();
      return box.left >= frame.left && box.right <= frame.right && box.top >= frame.top && box.bottom <= frame.bottom;
    });
  });
  await expect.poll(inside, { message: "in view while it is still spreading" }).toBe(true);
  await page.waitForTimeout(4_500);
  expect(await inside(), "in view once settled").toBe(true);
  await expect(page.getByRole("button", { name: "Fit graph" })).toBeInViewport({ ratio: 1 });
  await page.screenshot({ path: `${SHOTS}/map.png` });

  const frame = (await map.boundingBox())!;
  const node = page.locator(".graph-node").first();
  const dot = (await node.locator(".node-circle").boundingBox())!;
  const grab = { x: dot.x + dot.width * 0.8, y: dot.y + dot.height / 2 };
  await page.mouse.move(grab.x, grab.y);
  await page.mouse.down();
  await page.mouse.move(grab.x + 60, grab.y + 20, { steps: 6 });
  await page.waitForTimeout(200);
  const moved = (await node.locator(".node-circle").boundingBox())!;
  expect(Math.abs(moved.x - dot.x - 60), "held where it was taken hold of").toBeLessThan(6);
  await page.mouse.up();
  await expect(page.getByRole("complementary", { name: "Record inspector" })).toBeHidden();

  const start = await view();
  const spot = { x: frame.x + frame.width - 260, y: frame.y + 120 };
  await page.mouse.move(spot.x, spot.y);
  await page.mouse.wheel(30, 50);
  await expect.poll(view).toMatchObject({ x: start.x - 30, y: start.y - 50, k: start.k });
  await page.keyboard.down("Control");
  await page.mouse.wheel(0, -20);
  await page.keyboard.up("Control");
  await expect.poll(async () => (await view()).k).toBeGreaterThan(start.k);

  const before = await view();
  await page.mouse.down();
  for (let step = 1; step <= 6; step += 1) await page.mouse.move(spot.x - step * 20, spot.y);
  await page.mouse.up();
  await page.waitForTimeout(1_200);
  expect((await view()).x, "a flick carries on past the release").toBeLessThan(before.x - 122);
});

test("the rail fades its words and keeps its icons still", async ({ page }) => {
  await open(page, "home");
  const measure = () => page.evaluate(() => {
    const row = document.querySelector(".nav-link")!;
    return { icon: row.querySelector("svg")!.getBoundingClientRect().left, word: +getComputedStyle(row.querySelector("span")!).opacity };
  });
  const wide = await measure();
  await page.locator(".navigation-toggle").click();
  const early = await measure();
  expect(early.word, "the word is fading, not gone").toBeGreaterThan(0);
  await page.waitForTimeout(400);
  const rail = await measure();
  expect(rail.word).toBe(0);
  expect(Math.abs(rail.icon - wide.icon)).toBeLessThan(4);
  await page.screenshot({ path: `${SHOTS}/rail.png` });
  await page.locator(".navigation-toggle").click();
  await page.waitForTimeout(400);
  expect((await measure()).word).toBe(1);
});

test("menus open from their button, and the command palette at once", async ({ page }) => {
  await open(page, "new-chat");
  for (const name of [/^How much Raiker does without asking/, /^Tools/, /^(Add|Attach)/]) {
    await page.locator(".composer-card").getByRole("button", { name }).first().click();
    const motion = await page.evaluate(() => document.getAnimations().map((one) => (one as CSSAnimation).animationName));
    expect(motion, String(name)).toContain("raiker-menu");
    await page.waitForTimeout(250);
    await page.keyboard.press("Escape");
  }
  await page.keyboard.press("ControlOrMeta+k");
  const palette = page.locator(".palette");
  await expect(palette).toBeVisible();
  expect(await palette.evaluate((node) => getComputedStyle(node).animationName)).toBe("none");
});

test("a page scrolls under the bar, and nothing starts or stops behind it", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 640 });
  for (const theme of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme: theme });
    await open(page, "capabilities");
    const main = page.locator("#main");
    await main.evaluate((node) => { node.scrollTop = 0; });
    await page.waitForTimeout(300);
    const edge = () => page.locator(".topbar").evaluate((node) => getComputedStyle(node, "::before").borderBottomColor);
    const resting = await edge();
    const first = await page.evaluate(() => document.querySelector("#main > *")!.getBoundingClientRect().top - document.querySelector(".topbar")!.getBoundingClientRect().bottom);
    expect(first).toBeGreaterThan(8);
    await main.evaluate((node) => { node.scrollTop = 180; });
    await page.waitForTimeout(300);
    expect(await edge()).not.toBe(resting);
    await page.screenshot({ path: `${SHOTS}/scrolled-${theme}.png` });
  }
  await page.getByRole("button", { name: "Host", exact: false }).first().click();
  await page.waitForTimeout(250);
  await page.screenshot({ path: `${SHOTS}/host.png` });
});

test("more contrast firms text and edges and drops the glass", async ({ page }) => {
  const read = () => page.evaluate(() => {
    const card = document.querySelector(".composer-card")!;
    const root = getComputedStyle(document.documentElement);
    return { glass: getComputedStyle(card, "::before").backdropFilter, bar: getComputedStyle(document.querySelector(".topbar")!, "::before").backdropFilter, edge: getComputedStyle(card).borderTopColor, text: root.getPropertyValue("--text-2") };
  });
  for (const theme of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme: theme, contrast: "no-preference" });
    await open(page, "new-chat");
    const plain = await read();
    await page.emulateMedia({ colorScheme: theme, contrast: "more" });
    await page.waitForTimeout(300);
    const firm = await read();
    expect(plain.glass).toContain("blur");
    expect(firm).toMatchObject({ glass: "none", bar: "none" });
    expect(firm.edge).not.toBe(plain.edge);
    expect(firm.text).not.toBe(plain.text);
    await page.screenshot({ path: `${SHOTS}/contrast-${theme}.png` });
  }
});

test("Help starts below the top bar, docked and floating", async ({ page }) => {
  for (const width of [1440, 1000]) {
    await page.setViewportSize({ width, height: 800 });
    await open(page, "settings");
    await page.locator(".topbar").getByRole("button", { name: /help/i }).click();
    const panel = page.locator(".help-panel");
    await expect(panel.getByRole("heading", { name: "Help", exact: true })).toBeVisible();
    const [bar, box] = [(await page.locator(".topbar").boundingBox())!, (await panel.boundingBox())!];
    expect(Math.abs(box.y - (bar.y + bar.height)), `${width}`).toBeLessThan(2);
    await page.screenshot({ path: `${SHOTS}/help-${width}.png` });
    await panel.getByRole("button", { name: "Close help" }).click();
  }
});

test("nothing in a chat is drawn behind the composer", async ({ page }) => {
  test.skip(!HAS_LIVE_MODEL, "needs a local model");
  test.setTimeout(300_000);
  await useLocalModel(page);
  await sendTurn(page, "List the numbers 1 to 40 as a numbered list, one per line. Use no tools.");
  await expect(page.locator(".md-live")).toHaveCount(0, { timeout: 240_000 });
  await expect(page.getByRole("button", { name: "Send", exact: true })).toBeVisible({ timeout: 240_000 });
  await expect(page.locator(".composer-card")).toContainText(/% context/);
  await expect(page.getByText(/^Context \d+%$/), "the figure is not repeated").toHaveCount(0);
  await expect(page.locator(".message-bubble-raiker .markdown").last(), "chat text is 100% unless chosen").toHaveCSS("font-size", "16px");
  const thread = page.locator(".thread");
  for (const theme of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme: theme });
    // Halfway, so there is text at the edge.
    await thread.evaluate((node) => { node.scrollTop = (node.scrollHeight - node.clientHeight) / 2; });
    await page.waitForTimeout(300);
    expect(await thread.evaluate((node) => node.scrollHeight - node.clientHeight)).toBeGreaterThan(100);
    const [above, card] = [(await thread.boundingBox())!, (await page.locator(".composer-card").boundingBox())!];
    expect(above.y + above.height).toBeLessThanOrEqual(card.y);
    await page.screenshot({ path: `${SHOTS}/composer-${theme}.png` });
  }
});
