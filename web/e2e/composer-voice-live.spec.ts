/**
 * The composer's voice button: a press dictates, and once listening and speaking
 * are installed the arrow beside it also offers Talk. Voice is reported as
 * installed here; no engine runs. Live cases: docs/architecture/WEB_APP_LIVE_TEST.md.
 */
import { expect, test } from "@playwright/test";
import { capture } from "./capture";
import { signInAsOwner } from "./hosted-provider";
import { LIVE_BASE as BASE } from "./live";

const SHOTS = "../../output/playwright/composer-voice";
const SIZES = [
  { name: "desktop", width: 1280, height: 900 },
  { name: "iphone-upright", width: 402, height: 812 },
  { name: "iphone-sideways", width: 750, height: 402 },
];

test("RT-1230-VOICE-01 Talk sits beside the voice button, and Home opens Chat ready to talk", async ({ page }) => {
  test.setTimeout(120_000);
  await signInAsOwner(page, BASE);
  const more = page.locator("main").getByRole("button", { name: "More ways to speak" });

  await page.goto(`${BASE}/#/home`);
  await expect(page.getByRole("button", { name: "Dictate", exact: true })).toBeVisible();
  await expect(more, "not offered until voice is installed").toHaveCount(0);

  await page.route("**/api/voice/status", async (route) => {
    const answer = await route.fetch();
    const body = await answer.json();
    body.listening.state = body.speaking.state = "ready";
    await route.fulfill({ response: answer, json: body });
  });
  for (const size of SIZES) {
    await page.setViewportSize(size);
    for (const route of ["home", "new-chat"]) {
      await page.goto("about:blank");
      await page.goto(`${BASE}/#/${route}`);
      await more.click();
      const menu = page.getByRole("menu", { name: "Speak" });
      await expect(menu.getByRole("menuitem")).toHaveCount(2);
      const box = (await menu.boundingBox())!;
      expect(box.x).toBeGreaterThanOrEqual(0);
      expect(box.y).toBeGreaterThanOrEqual(0);
      expect(box.x + box.width).toBeLessThanOrEqual(size.width);
      expect(box.y + box.height).toBeLessThanOrEqual(size.height);
      await page.waitForTimeout(250);
      await capture(page, `${SHOTS}/${size.name}-${route}.png`);
      await page.keyboard.press("Escape");
      await expect(menu).toHaveCount(0);
      await expect(more).toBeFocused();
    }
  }
  await page.goto(`${BASE}/#/home`);
  await more.click();
  await page.getByRole("menuitem", { name: "Talk to Raiker (Preview)" }).click();
  await expect(page).toHaveURL(/#\/new-chat/);
  await expect(page.getByRole("button", { name: "End", exact: true }).or(page.getByRole("button", { name: /^End/ })).first()).toBeVisible();
  await capture(page, `${SHOTS}/talking.png`);
});
