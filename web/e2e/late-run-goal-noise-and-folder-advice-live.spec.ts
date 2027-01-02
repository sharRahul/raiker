/**
 * Small open findings, on a real local Ollama model.
 *
 * A run started well after its slot says so in its history.
 * Two throwaway prompts are not offered as a goal.
 * Each refused folder names the place that accepts it.
 *
 * Needs a fresh `raiker-web`, a running Ollama, RAIKER_LIVE_LOCAL_PROVIDER=ollama
 * and RAIKER_LIVE_LOCAL_MODEL. RAIKER_LIVE_WORKSPACE is the host's data folder.
 */
import { mkdirSync } from "node:fs";
import { join } from "node:path";

import { expect, test } from "@playwright/test";

import { capture } from "./capture";
import { signInAsOwner } from "./hosted-provider";
import { LIVE_BASE as BASE, LOCAL_MODEL, LOCAL_PROVIDER, sendTurn, useLocalModel } from "./live";

const SHOTS = join(import.meta.dirname, "..", "..", "docs", "plans", "screenshots", "working");
const WORKSPACE = process.env.RAIKER_LIVE_WORKSPACE ?? "";

test("late runs, throwaway prompts and folder advice", async ({ page }) => {
  test.skip(LOCAL_PROVIDER !== "ollama" || LOCAL_MODEL === "" || WORKSPACE === "", "needs a local Ollama model and the workspace path");
  test.setTimeout(600_000);
  await signInAsOwner(page, BASE);
  await useLocalModel(page, BASE);

  // Two short chats do not suggest a goal.
  for (const prompt of ["Reply with the single word: ready", "Now reply with the single word: done"]) {
    await page.goto(`${BASE}/#/home`);
    await page.goto(`${BASE}/#/chat`);
    await page.reload();
    const fresh = page.getByRole("button", { name: /^New chat/ }).first();
    if (await fresh.isVisible()) await fresh.click();
    const answered = page.waitForResponse((r) => r.url().includes("/api/goals/suggestion"), { timeout: 240_000 });
    await sendTurn(page, prompt);
    expect((await (await answered).json()).suggestion).toBeNull();
  }
  await expect(page.locator(".message-bubble-raiker").last()).toContainText(/done/i, { timeout: 240_000 });
  await expect(page.getByText(/This looks like an ongoing goal/)).toHaveCount(0);
  await capture(page, join(SHOTS, "rt-goal-20-no-offer.png"));

  // A run that starts late says so.
  const cookie = (await page.context().cookies()).find((c) => c.name === "raiker_csrf");
  const created = await page.request.post(`${BASE}/api/tasks`, {
    headers: cookie ? { "X-Raiker-CSRF": decodeURIComponent(cookie.value) } : {},
    data: {
      title: "Late digest",
      description: "Reply with the single word: ready",
      scheduled_at: new Date(Date.now() - 20 * 60_000).toISOString(),
    },
  });
  expect(created.status(), await created.text()).toBeLessThan(300);
  const { task_id: id } = await created.json();
  await expect
    .poll(async () => (await (await page.request.get(`${BASE}/api/tasks/${id}`)).json()).task.status, { timeout: 240_000 })
    .toBe("completed");
  await page.goto(`${BASE}/#/tasks?task=${id}`);
  const late = page.getByText(/Started 2\d minutes late\. It was due at \d\d:\d\d/).first();
  await expect(late).toBeVisible({ timeout: 30_000 });
  await capture(page, join(SHOTS, "rt-late-01-history.png"));

  // A folder inside the workspace gets different advice from one outside.
  const inside = join(WORKSPACE, "projects", "inside");
  mkdirSync(inside, { recursive: true });
  await page.goto(`${BASE}/#/projects`);
  await page.getByRole("button", { name: "Attach existing folder…" }).first().click();
  await page.getByLabel("Attached project name").fill("Inside");
  await page.getByLabel("Folder path").fill(inside);
  await page.getByRole("button", { name: "Attach folder" }).click();
  await expect(page.getByText(/connect it in Build → Repository → Local folder/).first()).toBeVisible();
  await capture(page, join(SHOTS, "rt-folder-01-projects.png"));
});
