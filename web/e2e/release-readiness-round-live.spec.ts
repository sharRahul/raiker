/**
 * Release readiness round, 2027-01-02 (docs/architecture/WEB_APP_LIVE_TEST.md).
 *
 * Needs a host on RAIKER_LIVE_BASE, RAIKER_LIVE_WORKSPACE naming its workspace,
 * and a local model (RAIKER_LIVE_LOCAL_PROVIDER, RAIKER_LIVE_LOCAL_MODEL).
 *
 * RT-READY-01  A step approved while its conversation is loading says what it was
 * RT-READY-02  Changes waiting to be applied are named in the sidebar
 * RT-READY-04  A large photo is sent at the size a model reads
 *              (RAIKER_LIVE_PHOTO, a JPEG over 2048 px)
 * RT-READY-05  A long Build conversation asks only for the records on screen
 *              (RAIKER_LIVE_LONG_SESSION, a conversation with 60 turns)
 */
import { execFileSync } from "node:child_process";
import { statSync } from "node:fs";
import { join, resolve } from "node:path";
import { expect, test, type Page } from "@playwright/test";

import { capture } from "./capture";
import { signInAsOwner } from "./hosted-provider";
import { HAS_LIVE_MODEL, LIVE_BASE as BASE, openAttachPanel, sendTurn, useLocalModel } from "./live";

const REPO = resolve(import.meta.dirname, "..", "..");
const SHOTS = join(REPO, "output", "playwright", "2027-01-02-release-readiness");
const WORKSPACE = process.env.RAIKER_LIVE_WORKSPACE ?? "";
const PHOTO = process.env.RAIKER_LIVE_PHOTO ?? "";
const LONG = process.env.RAIKER_LIVE_LONG_SESSION ?? "";

test.describe.configure({ mode: "serial" });
test.beforeEach(async ({ page }) => {
  page.setDefaultTimeout(30_000);
  await page.setViewportSize({ width: 1440, height: 900 });
  await signInAsOwner(page, BASE);
});

async function plantCopy(page: Page): Promise<string> {
  const { owner, session } = await page.evaluate(async () => {
    const who = await (await fetch("/api/auth/whoami")).json();
    const sessions = await (await fetch("/api/sessions?limit=20")).json();
    const real = sessions.find((item: { session_id: string }) => !/^sess_(inbox|long)/.test(item.session_id));
    return { owner: who.principal_id as string, session: (real?.session_id ?? "") as string };
  });
  expect(session, "this round needs one conversation on the host").not.toBe("");
  execFileSync(join(REPO, ".venv", "bin", "python"),
    ["-m", "scripts.live_task_copy_harness", WORKSPACE, owner, session, "changes"], { cwd: REPO });
  return session;
}

test("RT-READY-01 — a step approved while its conversation loads says what it was", async ({ page }) => {
  test.skip(!HAS_LIVE_MODEL, "set RAIKER_LIVE_LOCAL_PROVIDER and RAIKER_LIVE_LOCAL_MODEL");
  test.setTimeout(600_000);
  await useLocalModel(page);
  await page.goto(`${BASE}/#/capabilities?category=advanced`);
  await page.getByRole("button", { name: /Approval mode:/ }).click();
  await page.getByRole("menuitemradio", { name: /Ask first/ }).click();
  await page.goto(`${BASE}/#/new-chat`);
  await sendTurn(page, "Use write_file once to create ready-demo.txt containing exactly: ready. Do nothing else.");
  const yes = page.getByRole("button", { name: /^Yes, (just this once|with the parts I kept|save it)/ }).first();
  await expect(yes).toBeVisible({ timeout: 240_000 });
  await expect(page).toHaveURL(/session=/);
  // The conversation takes its time, so the decision is made before its rows exist.
  const session = new URL(page.url().replace("#/", "")).searchParams.get("session") ?? "";
  await page.route(`**/api/sessions/${session}`, async (route) => {
    await new Promise((done) => setTimeout(done, 4_000));
    await route.continue();
  });
  // Any moment the internal name is a label of its own, however short.
  await page.addInitScript(() => {
    const seen: string[] = [];
    Object.assign(window, { internalNames: seen });
    new MutationObserver(() => {
      for (const el of document.querySelectorAll("main *")) {
        if (el.childElementCount === 0 && el.textContent?.trim() === "write_file") seen.push(el.className);
      }
    }).observe(document, { subtree: true, childList: true, characterData: true });
  });
  await page.reload();
  const resumed = page.waitForResponse((response) => response.url().endsWith("/resume/stream"), { timeout: 60_000 });
  await yes.click();
  const body = await (await resumed).text();
  const settled = body.split("\n").filter((line) => line.startsWith("data:"))
    .map((line) => JSON.parse(line.slice(5)) as { kind?: string; payload?: Record<string, string> })
    .find((event) => event.kind === "tool");
  expect(settled?.payload).toMatchObject({ label: "Write file", status: "success" });
  expect(settled?.payload?.action).toContain("ready-demo.txt");
  await expect(yes).toHaveCount(0, { timeout: 60_000 });
  await expect(page.locator(".md-live")).toHaveCount(0, { timeout: 180_000 });
  expect(await page.evaluate(() => (window as unknown as { internalNames: string[] }).internalNames)).toEqual([]);
  await capture(page, join(SHOTS, "01-step-name.png"));
});

test("RT-READY-02 — waiting changes are named in the sidebar", async ({ page }) => {
  test.skip(!WORKSPACE, "set RAIKER_LIVE_WORKSPACE to the host's workspace");
  const session = await plantCopy(page);
  await page.goto(`${BASE}/#/chat?session=${session}`);
  await expect(page.getByRole("region", { name: "Sandbox changes" }).filter({ visible: true })).toBeVisible();
  await expect(page.getByText("Changes to apply").filter({ visible: true }).first()).toBeVisible();
  await page.screenshot({ path: join(SHOTS, "02-changes-to-apply.png") });
});

test("RT-READY-04 — a large photo is sent at the size a model reads", async ({ page }) => {
  test.skip(!PHOTO, "set RAIKER_LIVE_PHOTO to a large JPEG");
  await page.goto(`${BASE}/#/new-chat`);
  const sent: number[] = [];
  page.on("request", (request) => {
    if (request.method() === "POST") sent.push(request.postDataBuffer()?.length ?? 0);
  });
  await openAttachPanel(page.locator("form.composer").filter({ visible: true }));
  await page.getByLabel("Upload image").setInputFiles(PHOTO);
  await expect.poll(() => Math.max(0, ...sent), { timeout: 30_000 }).toBeGreaterThan(50_000);
  const original = statSync(PHOTO).size;
  console.log(`photo ${original} bytes, largest request ${Math.max(...sent)} bytes`);
  expect(Math.max(...sent)).toBeLessThan(original / 2);
  await expect(page.locator("form.composer img").filter({ visible: true }).first()).toBeVisible();
  await page.screenshot({ path: join(SHOTS, "04-photo.png") });
});

test("RT-READY-05 — a long Build conversation asks only for the records on screen", async ({ page }) => {
  test.skip(!LONG, "set RAIKER_LIVE_LONG_SESSION to a conversation with 60 turns");
  const asked = new Set<string>();
  page.on("request", (request) => {
    const turn = /\/turns\/([^/]+)\/(outcome|receipt)$/.exec(new URL(request.url()).pathname);
    if (turn) asked.add(`${turn[1]}/${turn[2]}`);
  });
  await page.goto(`${BASE}/#/build?session=${LONG}`);
  await expect(page.getByText("Answer 60", { exact: false }).filter({ visible: true }).first()).toBeVisible();
  await page.waitForTimeout(2_000);
  const opened = asked.size;
  await page.locator(".thread").filter({ visible: true }).evaluate((el) => el.scrollTo(0, 0));
  await page.waitForTimeout(2_000);
  console.log(`records asked for: ${opened} on opening, ${asked.size} after scrolling to the top`);
  expect(opened).toBeLessThan(60);
  expect(asked.size).toBeGreaterThan(opened);
});
