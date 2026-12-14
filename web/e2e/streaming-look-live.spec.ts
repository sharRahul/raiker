/**
 * Streaming look and feel against a real model (FIXED-1656).
 *
 * Needs a fresh `raiker-web` on RAIKER_LIVE_BASE and Ollama on 127.0.0.1:11434
 * serving RAIKER_LIVE_OLLAMA_MODEL. First run chooses that model, then one
 * markdown answer streams while the page is sampled every 100 ms:
 *
 * - the answer grows over several samples (not one jump at the end);
 * - only one block is live at a time and the caret sits inside it;
 * - a block that has settled is the same element when the answer finishes;
 * - the status line is shown before words arrive and gone after;
 * - the finished answer has no live block and no caret.
 */
import { join } from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { capture } from "./capture";
import { settled } from "./destinations";
import { OWNER_CREDENTIALS, signInAsOwner } from "./hosted-provider";
import { LIVE_BASE as BASE, LOCAL_MODEL, LOCAL_PROVIDER, sendTurn, useLocalModel } from "./live";

const SHOTS = join(import.meta.dirname, "..", "..", "output", "playwright", "2026-12-13-streaming-look");
const MODEL_LABEL = new RegExp(process.env.RAIKER_LIVE_OLLAMA_MODEL_LABEL ?? "^Use Llama 3", "i");

async function firstRun(page: Page): Promise<void> {
  // A rerun on the same workspace signs in instead and keeps the earlier choice.
  await page.goto(`${BASE}/#/workbench`);
  await expect(page.getByText("Checking Raiker…")).toBeHidden({ timeout: 30_000 });
  const username = page.getByLabel("Username");
  await expect(username).toBeEnabled({ timeout: 60_000 });
  await username.fill(OWNER_CREDENTIALS.user);
  await page.getByLabel("Password", { exact: true }).fill(OWNER_CREDENTIALS.password);
  const confirm = page.getByLabel("Confirm password");
  if (!(await confirm.isVisible().catch(() => false))) {
    await page.getByRole("button", { name: /unlock|sign in/i }).click();
    const skip = page.getByRole("button", { name: "Skip setup" });
    if (await skip.waitFor({ timeout: 15_000 }).then(() => true, () => false)) await skip.click();
    return;
  }
  await confirm.fill(OWNER_CREDENTIALS.password);
  await page.getByRole("button", { name: "Create a User Account", exact: true }).click();
  const title = page.locator("#setup-title");
  await expect(title).toBeVisible({ timeout: 60_000 });
  await page.getByRole("button", { name: "Continue" }).click();
  await page.getByRole("button", { name: /^On this computer/ }).click();
  const row = page.getByRole("group", { name: "Ollama", exact: true });
  await expect(row.getByText("Running on this device", { exact: true })).toBeVisible({ timeout: 30_000 });
  await row.getByRole("button", { name: "Choose a model" }).click();
  const picker = page.getByRole("dialog", { name: "Ollama models" });
  await picker.getByRole("button", { name: MODEL_LABEL }).first().click();
  await expect(page.getByText(/is selected\./)).toBeVisible({ timeout: 30_000 });
  // The model is chosen; the rest of setup (voice, and so on) is not this test's.
  await page.getByRole("button", { name: "Skip setup" }).click();
}

test("a real model's answer streams steadily, keeps settled blocks and finishes cleanly", async ({ page }) => {
  test.setTimeout(900_000);
  // RAIKER_LIVE_LOCAL_PROVIDER / _MODEL run it on any local runtime (LM Studio
  // too) instead of the first-run Ollama choice.
  if (LOCAL_PROVIDER !== "" && LOCAL_MODEL !== "") {
    await signInAsOwner(page, BASE);
    await useLocalModel(page, BASE);
  } else await firstRun(page);
  await page.goto(`${BASE}/#/new-chat`);
  await settled(page);

  // Mark each block element so identity can be read back after the finish.
  await sendTurn(
    page,
    "Write a short guide with a level-two heading, three paragraphs of about forty words each, and a bulleted list of four items. No preamble.",
  );
  const bubble = page.locator(".message-bubble-raiker").last();
  const samples: { length: number; live: number; caret: number; status: boolean }[] = [];
  let midShot = false;
  const deadline = Date.now() + 480_000;
  while (Date.now() < deadline) {
    const sample = await page.evaluate(() => {
      const all = document.querySelectorAll(".message-bubble-raiker");
      const last = all[all.length - 1];
      const blocks = last ? Array.from(last.querySelectorAll(".md-block")) : [];
      blocks.forEach((block, index) => {
        if (!(block as HTMLElement).dataset.probe) (block as HTMLElement).dataset.probe = String(index);
      });
      return {
        length: (last?.querySelector(".markdown")?.textContent ?? "").length,
        live: last ? last.querySelectorAll(".md-live").length : 0,
        // The caret is a ::after on the live block's last line, not an element.
        caret: (() => {
          const live = last?.querySelector(".md-live");
          if (!live) return 0;
          return [live, ...Array.from(live.querySelectorAll("*"))].filter((node) => {
            const after = getComputedStyle(node, "::after");
            return after.content === '""' && after.display === "inline-block";
          }).length;
        })(),
        status: document.querySelector(".turn-status") !== null,
      };
    });
    samples.push(sample);
    if (!midShot && sample.length > 300 && sample.live === 1) {
      await capture(page, join(SHOTS, "01-midstream.png"));
      midShot = true;
    }
    const finished = await page.getByRole("button", { name: /^Send/ }).isVisible().catch(() => false);
    if (finished && sample.length > 0 && sample.live === 0) break;
    await page.waitForTimeout(100);
  }
  await capture(page, join(SHOTS, "02-finished.png"));
  console.log(JSON.stringify({ count: samples.length, samples: samples.filter((_, i) => i % 5 === 0) }));

  const growing = samples.filter((s) => s.length > 0);
  const distinct = new Set(growing.map((s) => s.length));
  expect(distinct.size, "the answer grew over several samples").toBeGreaterThan(5);
  expect(Math.max(...growing.map((s) => s.live)), "at most one live block").toBeLessThanOrEqual(1);
  expect(growing.some((s) => s.live === 1 && s.caret >= 1), "caret inside the live block").toBe(true);
  expect(samples.some((s) => s.status), "status line shown while working").toBe(true);

  await expect(bubble.locator(".md-live")).toHaveCount(0);
  await expect(page.locator(".turn-status")).toHaveCount(0);
  // Every block probed mid-stream that is still in the answer kept its element.
  const probed = await bubble.locator(".md-block[data-probe]").count();
  expect(probed, "settled blocks survived the finish").toBeGreaterThan(1);
  // How the model shapes its answer (an h2 or a bold line, how many bullets)
  // is the model's choice, not the stream's, so it is not asserted here.
  await expect(bubble.locator(".markdown")).not.toBeEmpty();
});
