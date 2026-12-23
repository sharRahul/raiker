/**
 * Two follow-ups from earlier live rounds, on a real local Ollama model.
 *
 * RT-WAIT-01 — a run that comes due while Ollama is not up waits for it and
 * then completes, instead of being refused.
 * RT-PAUSE-12 — *nothing left to pause* goes away when the next turn starts.
 *
 * The spec starts and stops Ollama itself, so Ollama must not be running.
 * Needs a fresh `raiker-web`, RAIKER_LIVE_LOCAL_PROVIDER=ollama and
 * RAIKER_LIVE_LOCAL_MODEL naming an installed model.
 */
import { spawn, spawnSync, type ChildProcess } from "node:child_process";
import { join } from "node:path";

import { expect, test, type Page } from "@playwright/test";

import { capture } from "./capture";
import { signInAsOwner } from "./hosted-provider";
import { LIVE_BASE as BASE, LOCAL_MODEL, LOCAL_PROVIDER, sendTurn, useLocalModel } from "./live";

const SHOTS = join(import.meta.dirname, "..", "..", "docs", "plans", "screenshots", "working");
const OLLAMA = "http://127.0.0.1:11434/api/version";
let server: ChildProcess | null = null;

async function ollamaUp(): Promise<boolean> {
  return fetch(OLLAMA).then((r) => r.ok, () => false);
}
async function startOllama(): Promise<void> {
  server = spawn("ollama", ["serve"], { stdio: "ignore" });
  await expect.poll(ollamaUp, { timeout: 60_000 }).toBe(true);
}
async function stopOllama(): Promise<void> {
  if (server?.pid === undefined) return;
  // Only the process tree this spec started.
  if (process.platform === "win32") spawnSync("taskkill", ["/PID", String(server.pid), "/T", "/F"]);
  else server.kill();
  server = null;
  await expect.poll(ollamaUp, { timeout: 30_000 }).toBe(false);
}
async function csrf(page: Page): Promise<Record<string, string>> {
  const cookie = (await page.context().cookies()).find((c) => c.name === "raiker_csrf");
  return cookie ? { "X-Raiker-CSRF": decodeURIComponent(cookie.value) } : {};
}

test.afterEach(stopOllama);

test("a due run waits for Ollama, and a leftover pause notice ends with its turn", async ({ page }) => {
  test.skip(LOCAL_PROVIDER !== "ollama" || LOCAL_MODEL === "", "needs a local Ollama model");
  test.skip(await ollamaUp(), "Ollama is already running; this spec starts and stops its own");
  test.setTimeout(900_000);

  await startOllama();
  await signInAsOwner(page, BASE);
  await useLocalModel(page, BASE);

  // RT-PAUSE-12 — pause while a plain answer is being written.
  await sendTurn(page, "Write three short paragraphs about lighthouses. Use no tools.");
  await expect(page.locator(".message-bubble-raiker").last()).toContainText(/\w+ \w+ \w+/, { timeout: 240_000 });
  await page.getByRole("button", { name: "Pause", exact: true }).click();
  const notice = page.getByText(/there was nothing left to pause/);
  await expect(notice).toBeVisible({ timeout: 240_000 });
  await capture(page, join(SHOTS, "rt-pause-12-notice.png"));
  await sendTurn(page, "Now reply with the single word: done");
  await expect(notice).toHaveCount(0);
  await expect(page.locator(".message-bubble-raiker")).toHaveCount(2, { timeout: 240_000 });
  await expect(page.getByRole("button", { name: "Pause", exact: true })).toHaveCount(0, { timeout: 240_000 });
  await expect(notice).toHaveCount(0);
  await capture(page, join(SHOTS, "rt-pause-12-next-turn.png"));

  // RT-WAIT-01 — due while Ollama is down.
  await stopOllama();
  const created = await page.request.post(`${BASE}/api/tasks`, {
    headers: await csrf(page),
    data: {
      title: "Local digest",
      description: "Reply with the single word: ready",
      scheduled_at: new Date(Date.now() + 2_000).toISOString(),
    },
  });
  expect(created.status(), await created.text()).toBeLessThan(300);
  const { task_id: id } = await created.json();
  const read = async () =>
    ((await (await page.request.get(`${BASE}/api/tasks`)).json()) as Record<string, string>[]).find((t) => t.task_id === id);
  await expect.poll(async () => (await read())?.current_step, { timeout: 120_000 }).toBe("Waiting for Ollama to start");
  expect((await read())?.status).toBe("queued");
  await page.goto(`${BASE}/#/tasks`);
  await expect(page.getByText(/Waiting for Ollama to start\. Raiker looks again every minute\./).first()).toBeVisible({ timeout: 30_000 });
  await capture(page, join(SHOTS, "rt-wait-01-waiting.png"));
  await startOllama();
  await expect.poll(async () => (await read())?.status, { timeout: 420_000, intervals: [3_000] }).toBe("completed");
  await page.reload();
  await expect(page.getByText("Local digest").first()).toBeVisible({ timeout: 30_000 });
  await capture(page, join(SHOTS, "rt-wait-01-completed.png"));
});
