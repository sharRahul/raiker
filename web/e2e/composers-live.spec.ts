/**
 * RT-COMP — one composer on every page (2026-12-30).
 *
 * Home, Chat, Build, Design and Tasks: the same frame, control order, sizes and
 * send button at four widths; no control over another; every pop-up inside its
 * panel and the window, taking focus and giving it back. Sends nothing.
 *
 * It rests as one line and opens on a click, Tab or a first letter; these cases
 * open it first, and RT-COMP-09 to 12 check the resting line itself.
 */
import { expect, test, type Locator, type Page } from "@playwright/test";
import { capture } from "./capture";
import { signInAsOwner } from "./hosted-provider";
import { HAS_LIVE_MODEL, LIVE_BASE as BASE, openAttachPanel, useLocalModel } from "./live";

const PAGES = [
  { name: "home", route: "home", card: ".home-composer" },
  { name: "chat", route: "new-chat", card: ".chat-composer" },
  { name: "build", route: "build", card: ".composer-build" },
  { name: "design", route: "design", card: ".design-composer" },
  { name: "tasks", route: "work?tab=tasks", card: ".composer-task" },
] as const;
const SHOTS = "../../output/playwright/composers";
const POPUP = ":is(.menu, .panel, .inspector, .model-menu, .mode-menu):visible";

async function open(page: Page, route: string, card: string, opened = true): Promise<Locator> {
  await page.goto("about:blank");
  await page.goto(`${BASE}/#/${route}`);
  const found = page.locator(`${card}:visible`);
  await expect(found).toBeVisible({ timeout: 30_000 });
  await expect(found.getByRole("button", { name: /Reading models|Checking mode/ })).toHaveCount(0, { timeout: 30_000 });
  await page.waitForTimeout(400);
  if (opened) {
    await found.locator("textarea").click();
    await expect(resting(page)).toHaveCount(0);
  }
  return found;
}

const resting = (page: Page) => page.locator("form.composer.resting:visible");

/** What is drawn in the bar: sizes, and any control over another or outside the card. */
function bar(card: Locator) {
  return card.evaluate((node) => {
    const box = node.getBoundingClientRect();
    const controls = [...node.querySelectorAll<HTMLElement>(".composer-bar button, .composer-bar select")]
      .filter((el) => el.getClientRects().length > 0 && !el.closest(".menu, .panel, .inspector, .model-menu, .mode-menu"))
      .map((el) => ({ el, r: el.getBoundingClientRect(), name: el.getAttribute("aria-label") ?? el.textContent!.trim() }));
    const wrong: string[] = [];
    for (const a of controls) {
      if (a.r.left < box.left || a.r.right > box.right + 0.5) wrong.push(`${a.name} leaves the card`);
      for (const b of controls) {
        if (a === b || a.el.contains(b.el) || b.el.contains(a.el)) continue;
        if (a.r.left < b.r.right - 1 && b.r.left < a.r.right - 1 && a.r.top < b.r.bottom - 1 && b.r.top < a.r.bottom - 1) wrong.push(`${a.name} over ${b.name}`);
      }
    }
    const sized = controls.filter((c) => c.el.matches(".action-trigger, .mode-trigger, .chip, .model-trigger, .voice-button, .schedule-toggle, .talk-button, .send"));
    const main = node.closest("main")?.getBoundingClientRect() ?? document.body.getBoundingClientRect();
    return { wrong, padding: getComputedStyle(node).padding, prompt: Math.round(node.querySelector("textarea")!.getBoundingClientRect().height), floor: Math.round(window.innerHeight - box.bottom), heights: [...new Set(sized.map((c) => Math.round(c.r.height)))], width: Math.round(box.width), offCentre: Math.round(Math.abs((box.left + box.right) / 2 - (main.left + main.right) / 2)) };
  });
}

for (const width of [1440, 1024, 760, 390]) {
  test(`every composer has one shape and working pop-ups at ${width}px`, async ({ page }) => {
    test.setTimeout(300_000);
    page.setDefaultTimeout(10_000);
    await page.setViewportSize({ width, height: 900 });
    await signInAsOwner(page, BASE);
    const widths: Record<string, number> = {};
    const shapes: Record<string, string> = {};
    for (const { name, route, card: selector } of PAGES) {
      const card = await open(page, route, selector);
      const drawn = await bar(card);
      widths[name] = drawn.width;
      // Home sits under its greeting; the other four stand on the page's floor.
      shapes[name] = `${drawn.padding} / ${drawn.prompt}px${name === "home" ? "" : ` / ${drawn.floor}px`}`;
      expect.soft(drawn.wrong, `${name}: controls`).toEqual([]);
      expect.soft(drawn.heights, `${name}: one control height`).toHaveLength(1);
      expect.soft(drawn.offCentre, `${name}: centred`).toBeLessThanOrEqual(8);
      await capture(page, `${SHOTS}/${width}-${name}.png`);
      const triggers = card.locator('.composer-bar button[aria-haspopup]:not([disabled])');
      for (let index = 0; index < (await triggers.count()); index += 1) {
        const trigger = triggers.nth(index);
        const label = await trigger.getAttribute("aria-label");
        await trigger.click();
        const panel = card.locator(".composer-bar").locator(POPUP).first();
        await expect(panel, `${name}: ${label} opens`).toBeVisible();
        await expect.poll(() => panel.evaluate((el) => el.contains(document.activeElement)), { message: `${name}: ${label} takes focus` }).toBe(true);
        await page.waitForTimeout(200);
        const fit = await panel.evaluate((el) => {
          const box = el.getBoundingClientRect();
          const text = [...el.querySelectorAll("*")].filter((n) => !n.closest(".sr-only")).map((n) => n.getBoundingClientRect().right);
          return { spill: Math.round(Math.max(box.right, ...text) - box.right), left: box.left, right: box.right - window.innerWidth, top: box.top };
        });
        expect.soft(fit.spill, `${name}: ${label} text stays in its panel`).toBeLessThanOrEqual(0);
        expect.soft(fit.left, `${name}: ${label} left edge`).toBeGreaterThanOrEqual(0);
        expect.soft(fit.right, `${name}: ${label} right edge`).toBeLessThanOrEqual(0);
        expect.soft(fit.top, `${name}: ${label} top edge`).toBeGreaterThanOrEqual(0);
        await capture(page, `${SHOTS}/${width}-${name}-popup-${index}.png`);
        await page.keyboard.press("Escape");
        await expect(panel).toHaveCount(0);
        await expect(trigger).toBeFocused();
      }
    }
    expect.soft(Math.max(...Object.values(widths)) - Math.min(...Object.values(widths)), JSON.stringify(widths)).toBeLessThanOrEqual(2);
    const { home, ...docked } = shapes;
    expect.soft(new Set(Object.values(docked)).size, JSON.stringify(shapes)).toBe(1);
    expect.soft(docked.chat!.startsWith(home!), JSON.stringify(shapes)).toBe(true);
  });
}

for (const width of [1440, 1024, 760, 390]) {
  test(`every composer rests as one line at ${width}px, and opens and closes`, async ({ page }) => {
    test.setTimeout(120_000);
    await page.setViewportSize({ width, height: 900 });
    await signInAsOwner(page, BASE);
    for (const { name, route, card: selector } of PAGES) {
      const card = await open(page, route, selector, false);
      await expect(resting(page), name).toHaveCount(1);
      const drawn = await card.evaluate((node) => {
        const at = (selector: string) => [...node.querySelectorAll<HTMLElement>(selector)].find((el) => el.getClientRects().length > 0)?.getBoundingClientRect();
        const middle = (r?: DOMRect) => (r ? (r.top + r.bottom) / 2 : NaN);
        const prompt = at("textarea")!, add = at(".action-trigger")!, voice = at(".voice-button")!, model = at(".model-trigger")!;
        const box = node.getBoundingClientRect();
        return {
          line: Math.max(Math.abs(middle(prompt) - middle(add)), Math.abs(middle(prompt) - middle(voice))),
          under: model.top - prompt.bottom, apart: prompt.left - add.right, edge: box.right - model.right,
          tools: Boolean(at(".is-tools")), send: Boolean(at(".send")),
        };
      });
      expect.soft(drawn.line, `${name}: +, prompt and microphone on one line`).toBeLessThanOrEqual(1);
      expect.soft(drawn.under, `${name}: model under the box`).toBeGreaterThan(0);
      expect.soft(drawn.apart, `${name}: + beside the prompt`).toBeGreaterThanOrEqual(0);
      expect.soft(drawn.edge, `${name}: small text inside the card`).toBeGreaterThanOrEqual(0);
      expect.soft([drawn.tools, drawn.send], `${name}: only the resting controls`).toEqual([false, false]);
      expect.soft((await bar(card)).wrong, `${name}: nothing overlaps`).toEqual([]);
      await capture(page, `${SHOTS}/rest-${width}-${name}.png`);

      await card.locator("textarea").click();
      await expect(resting(page), `${name}: a click opens it`).toHaveCount(0);
      await page.mouse.click(width - 4, 240);
      await expect(resting(page), `${name}: leaving it empty rests it`).toHaveCount(1);
      // A control pressed at rest opens the composer and its own menu, in one click.
      await card.getByRole("button", { name: /^Model for this turn/ }).click();
      await expect(page.getByRole("menu", { name: "Models" }), `${name}: the model menu opens`).toBeVisible();
      await expect(resting(page)).toHaveCount(0);
      await page.keyboard.press("Escape");
    }
  });
}

test("typing, a draft and a pressed starter all keep what the owner meant", async ({ page }) => {
  test.setTimeout(120_000);
  await page.setViewportSize({ width: 1440, height: 900 });
  await signInAsOwner(page, BASE);
  const chat = await open(page, "new-chat", ".chat-composer", false);
  await chat.locator("textarea").focus();
  await page.keyboard.type("Hello");
  await expect(resting(page)).toHaveCount(0);
  await expect(chat.locator("textarea")).toHaveValue("Hello");
  await page.locator("main").click({ position: { x: 5, y: 200 } });
  await expect(resting(page)).toHaveCount(0);
  await chat.locator("textarea").fill("");
  // Home closes up as it is left, and the starter under it still gets its click.
  await open(page, "home", ".home-composer");
  const under = page.locator("main").getByRole("button", { name: "Not now" });
  if (await under.count()) {
    await under.first().click();
    await expect(under).toHaveCount(0);
    await expect(resting(page)).toHaveCount(1);
  }
});

test("a side panel makes Build's composer compact instead of crowding it", async ({ page }) => {
  test.setTimeout(120_000);
  await signInAsOwner(page, BASE);
  for (const width of [1440, 1024]) {
    await page.setViewportSize({ width, height: 900 });
    const card = await open(page, "build", ".composer-build");
    await page.getByRole("button", { name: /terminal/i }).first().click();
    await page.waitForTimeout(600);
    const drawn = await bar(card);
    expect.soft(drawn.wrong, `${width}`).toEqual([]);
    await capture(page, `${SHOTS}/${width}-build-terminal.png`);
  }
});

test("the send key creates one task, and the list never shows under the composer", async ({ page }) => {
  test.setTimeout(120_000);
  await signInAsOwner(page, BASE);
  await page.setViewportSize({ width: 1440, height: 900 });
  const card = await open(page, "work?tab=tasks", ".composer-task");
  const gap = () => page.locator(".task-dock").evaluate((dock) => Math.round(dock.closest("main")!.getBoundingClientRect().bottom - dock.getBoundingClientRect().bottom));
  await expect.poll(gap).toBeLessThanOrEqual(1);
  const created: unknown[] = [];
  await page.route("**/api/tasks", (route) => {
    if (route.request().method() !== "POST") return route.fallback();
    created.push(route.request().postDataJSON());
    return route.fulfill({ status: 409, json: { detail: { reason_code: "held_by_test" } } });
  });
  const box = card.getByRole("textbox").first();
  await box.fill("List the files I changed today");
  await expect(card.getByRole("button", { name: "Create task" })).toBeEnabled();
  await box.press("Shift+Enter");
  expect(created).toHaveLength(0);
  await box.press("Enter");
  await expect.poll(() => created.length).toBe(1);
});

test("a draft rests as one row, and the list lines up with the composer", async ({ page }) => {
  await signInAsOwner(page, BASE);
  await page.setViewportSize({ width: 1440, height: 900 });
  const card = await open(page, "work?tab=tasks", ".composer-task");
  const drafts = page.locator(".drafts > .card");
  test.skip((await drafts.count()) === 0, "needs a draft routine");
  const row = (await drafts.first().boundingBox())!;
  const box = (await card.boundingBox())!;
  expect(row.height).toBeLessThan(100);
  expect(Math.abs(row.x - box.x)).toBeLessThanOrEqual(1);
  expect(Math.abs(row.width - box.width)).toBeLessThanOrEqual(1);
  await expect(page.getByText("No work queued")).toHaveCount(0);
  await drafts.first().getByRole("button", { name: "Edit" }).click();
  await expect(drafts.first().getByLabel("Name")).toBeVisible();
  await capture(page, `${SHOTS}/draft-open.png`);
  await drafts.first().getByRole("button", { name: "Cancel" }).click();
  await expect(drafts.first().getByLabel("Name")).toHaveCount(0);
});

test("the top bar and page tools are icons that say what they are", async ({ page }) => {
  await signInAsOwner(page, BASE);
  for (const width of [1440, 1024]) {
    await page.setViewportSize({ width, height: 900 });
    for (const route of ["new-chat", "build", "work?tab=tasks"]) {
      await page.goto(`${BASE}/#/${route}`);
      await expect(page.getByRole("button", { name: "Host: running" })).toBeVisible();
      await page.waitForTimeout(500);
      const icons = await page.locator(".btn.icon-only:visible").evaluateAll((nodes) => nodes.map((node) => {
        const box = node.getBoundingClientRect();
        return { name: node.getAttribute("aria-label") ?? "", tip: node.getAttribute("title") ?? "", bar: node.closest(".topbar") !== null, width: Math.round(box.width), height: Math.round(box.height) };
      }));
      expect(icons.length).toBeGreaterThanOrEqual(6);
      for (const icon of icons) {
        expect.soft(icon.name, JSON.stringify(icon)).not.toBe("");
        expect.soft(icon.tip, JSON.stringify(icon)).not.toBe("");
        expect.soft(Math.min(icon.width, icon.height), JSON.stringify(icon)).toBeGreaterThanOrEqual(28);
      }
      expect.soft(new Set(icons.filter((i) => i.bar).map((i) => `${i.width}x${i.height}`)).size, route).toBe(1);
      await capture(page, `${SHOTS}/icons-${width}-${route.split("?")[0]}.png`);
    }
  }
  const incognito = page.getByRole("switch", { name: "Incognito for this conversation" });
  await page.goto(`${BASE}/#/new-chat`);
  await incognito.click();
  await expect(incognito).toHaveAttribute("aria-checked", "true");
  await expect(incognito).toHaveText("On");
  await capture(page, `${SHOTS}/incognito-on.png`);
});

test("in dark, the five composers keep their shape", async ({ page }) => {
  test.setTimeout(120_000);
  await page.emulateMedia({ colorScheme: "dark" });
  await page.setViewportSize({ width: 1440, height: 900 });
  await signInAsOwner(page, BASE);
  for (const { name, route, card: selector } of PAGES) {
    const card = await open(page, route, selector, false);
    await page.evaluate(() => document.documentElement.setAttribute("data-theme", "dark"));
    await capture(page, `${SHOTS}/dark-rest-${name}.png`);
    await card.locator("textarea").click();
    expect.soft((await bar(card)).wrong, name).toEqual([]);
    await capture(page, `${SHOTS}/dark-${name}.png`);
  }
});

test("a message and its file go from Home to Chat and are answered", async ({ page }) => {
  test.skip(!HAS_LIVE_MODEL, "needs a local model");
  test.setTimeout(240_000);
  await signInAsOwner(page, BASE);
  await useLocalModel(page);
  const card = await open(page, "home", ".home-composer");
  await openAttachPanel(card);
  await card.getByLabel("Upload document").setInputFiles({
    name: "code-word.txt", mimeType: "text/plain", buffer: Buffer.from("The code word is MARIGOLD."),
  });
  await expect(card.getByText("code-word.txt")).toBeVisible({ timeout: 30_000 });
  // Send waits for the upload; Enter before then does nothing, as the button shows.
  await expect(card.locator("[data-attach-panel]")).toHaveCount(0);
  await expect(card.getByRole("textbox").first()).toBeFocused();
  await card.getByRole("textbox").first().fill("What is the code word in the attached file? Reply with just the word.");
  await expect(card.getByRole("button", { name: "Send" })).toBeEnabled();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/#\/(new-)?chat/);
  // Finished, and said in the answer rather than only in its thinking.
  // (A plain answer has no receipt line, so the answer's own actions say it.)
  await expect(page.getByRole("button", { name: "Copy response" }).last()).toBeVisible({ timeout: 180_000 });
  await expect(page.locator("main .markdown:not(.muted)").last()).toContainText("MARIGOLD");
  // The turn is over and the prompt is empty, so the composer rests again.
  await expect(resting(page)).toHaveCount(1);
  await capture(page, `${SHOTS}/home-to-chat.png`);
});
