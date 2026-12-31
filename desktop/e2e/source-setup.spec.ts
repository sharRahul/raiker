// SPDX-License-Identifier: Apache-2.0
/**
 * Installing a source checkout in the Setup window, with a stand-in installer
 * and host: the live line, the clock, a failure with its reason, Try again,
 * what is left to do, and Raiker opening afterwards.
 */
import { existsSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

import { _electron as electron, expect, test } from "@playwright/test";

const SHELL_DIR = join(__dirname, "..");
const SHOTS = process.env.RAIKER_DESKTOP_SHOTS;

const INSTALLER = `
const fs = require("fs");
const say = (event) => console.log(JSON.stringify(event));
const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const again = fs.existsSync(process.argv[2]);
fs.writeFileSync(process.argv[2], "");
(async () => {
  say({ type: "manifest", stages: [{ id: "install-1", title: "Web build" }, { id: "install-2", title: "Sandbox runner" }] });
  say({ type: "stage", id: "install-1", state: "running" });
  say({ type: "activity", id: "install-1", line: "transforming 1482 modules" });
  for (let line = 1; line <= 80; line += 1) say({ type: "log", line: "line " + line });
  if (!again) {
    // Keep the live step on screen until the test has inspected its clock and log.
    const deadline = Date.now() + 30000;
    while (!fs.existsSync(process.argv[3]) && Date.now() < deadline) await wait(50);
    say({ type: "stage", id: "install-1", state: "failed" });
    say({ type: "failed", cause: "The web build failed.", detail: "Module not found." });
    process.exit(1);
  }
  say({ type: "stage", id: "install-1", state: "done", detail: "" });
  say({ type: "stage", id: "install-2", state: "running" });
  say({ type: "stage", id: "install-2", state: "skipped", detail: "Skipped, needs Rust" });
  say({ type: "complete", notes: [{ label: "Sandbox runner", text: "Install Rust, then run setup again." }] });
})();`;

const HOST = `
const fs = require("fs");
const args = process.argv.slice(2);
if (args[0] === "system-check") {
  fs.writeFileSync(args[2], JSON.stringify({ checks: [], blocking: [], ready: true }));
} else if (args[0] === "desktop") {
  fs.writeFileSync(__dirname + "/shortcut", args.join(" "));
} else {
  const server = require("http").createServer((request, response) => {
    const health = request.url === "/api/health";
    response.writeHead(200, { "content-type": health ? "application/json" : "text/html" });
    response.end(health ? '{"store":"ok","text_search_engine":"fts5"}' : "<title>Fixture Raiker</title>");
  });
  server.listen(0, "127.0.0.1", () =>
    fs.writeFileSync(args[args.indexOf("--ready-file") + 1], JSON.stringify({ url: "http://127.0.0.1:" + server.address().port + "/" })));
  setTimeout(() => process.exit(0), 60000);
}`;

test("every setup step is in view without scrolling, at any size the window allows", async () => {
  const folder = mkdtempSync(join(tmpdir(), "raiker-setup-fit-"));
  const titles = ["Node.js", "Python packages", "Web packages", "Web build", "Desktop packages", "Desktop build", "Desktop window (Electron)", "Sandbox runner", "Check that Raiker starts"];
  const installer = join(folder, "installer.js");
  writeFileSync(installer, `const say = (e) => console.log(JSON.stringify(e)); const s = ${JSON.stringify(titles)};
say({ type: "manifest", stages: s.map((title, i) => ({ id: "install-" + i, title })) });
s.forEach((_, i) => { say({ type: "stage", id: "install-" + i, state: "running" }); say({ type: "stage", id: "install-" + i, state: "done", detail: "Up to date" }); });
say({ type: "complete", notes: [] });`);
  const host = join(folder, "host.js");
  const checks = Array.from({ length: 8 }, (_, i) => ({ id: "c" + i, label: "Free storage " + i, state: i === 5 ? "warn" : "pass", detail: "256.1 GB free where Raiker keeps its data on this computer", remedy: "" }));
  // The host never becomes ready, so the page stays on its longest state.
  writeFileSync(host, `const args = process.argv.slice(2);
if (args[0] === "system-check") require("fs").writeFileSync(args[2], JSON.stringify({ checks: ${JSON.stringify(checks)}, blocking: [], ready: true }));
else setTimeout(() => process.exit(0), 30000);`);
  const app = await electron.launch({
    args: ["--no-sandbox", SHELL_DIR, "--raiker-setup-command", JSON.stringify(["node", installer]), "--raiker-setup-opened", join(folder, "opened")],
    env: { ...process.env, RAIKER_DESKTOP_USER_DATA: join(folder, "profile"), RAIKER_HOST_COMMAND: JSON.stringify(["node", host]) },
  });
  try {
    const page = await app.firstWindow();
    await expect(page.locator("#stages li.stage")).toHaveCount(12);
    await expect(page.locator(".check")).toHaveCount(8);
    const hidden = () => page.evaluate(() => {
      const list = document.getElementById("stages")!;
      return Math.max(list.scrollHeight - list.clientHeight, document.documentElement.scrollHeight - window.innerHeight);
    });
    for (const log of ["closed", "open"]) {
      if (log === "open") await page.getByRole("button", { name: "Show details" }).click();
      for (const height of [700, 620]) {
        await app.evaluate(({ BrowserWindow }, tall) => BrowserWindow.getAllWindows()[0].setSize(880, tall), height);
        await expect.poll(() => page.evaluate((tall) => Math.abs(window.outerHeight - tall), height)).toBeLessThan(40);
        if (SHOTS) await page.waitForTimeout(700);
        if (SHOTS) await page.screenshot({ path: join(SHOTS, `setup-fit-${height}-${log}.png`) });
        await expect.poll(hidden, `${height} px, details ${log}`).toBeLessThanOrEqual(0);
      }
    }
  } finally {
    await app.evaluate(({ app: shell }) => shell.exit(0)).catch(() => undefined);
  }
});

test("a source checkout is installed in the window: live line, clock, failure, retry, ready", async () => {
  const folder = mkdtempSync(join(tmpdir(), "raiker-source-setup-"));
  const file = (name: string, body = "") => {
    if (body) writeFileSync(join(folder, name), body);
    return join(folder, name);
  };
  const app = await electron.launch({
    args: ["--no-sandbox", SHELL_DIR,
      "--raiker-setup-command", JSON.stringify(["node", file("installer.js", INSTALLER), file("ran"), file("fail-now")]),
      "--raiker-setup-opened", file("opened")],
    env: {
      ...process.env,
      RAIKER_DESKTOP_USER_DATA: join(folder, "profile"),
      RAIKER_HOST_COMMAND: JSON.stringify(["node", file("host.js", HOST)]),
    },
  });
  const page = await app.firstWindow();
  const shot = async (name: string) => { if (SHOTS) await page.screenshot({ path: join(SHOTS, `source-setup-${name}.png`) }); };

  // It starts by itself, and lists this computer's checks after the install steps.
  await expect(page.locator("#stages li")).toHaveCount(5);
  await expect(page.getByText("transforming 1482 modules")).toBeVisible();
  await expect.poll(() => existsSync(file("opened"))).toBe(true);
  await expect(page.locator("#progress-time")).toHaveText(/^· (?:[2-9]|[1-9]\d)s$/);
  await expect(page.locator("#stage-install-1 .stage-time")).toHaveText(/^(?:[2-9]|[1-9]\d)s$/);
  await shot("1-running");
  await page.getByRole("button", { name: "Show details" }).click();
  // The pane opens at the newest line, not the oldest.
  await expect(page.locator("#log")).toHaveText(/line 1\n[^]*line 80$/);
  expect(await page.locator("#log").evaluate((log) => log.scrollHeight - log.clientHeight - log.scrollTop)).toBeLessThan(4);

  writeFileSync(file("fail-now"), "");
  await expect(page.getByRole("heading", { name: "Setup didn't finish" })).toBeVisible();
  await expect(page.locator("#failed-cause")).toHaveText("The web build failed.");
  await expect(page.locator("#failed-detail")).toHaveText("Module not found.");
  await shot("2-failed");

  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByRole("heading", { name: "Raiker is ready" })).toBeVisible({ timeout: 30_000 });
  await expect(page.locator("#ready-notes")).toHaveText("Sandbox runner: Install Rust, then run setup again.");
  await expect(page.getByRole("button", { name: "Installation details" })).toBeVisible();
  await shot("3-ready");
  await page.getByRole("button", { name: "Add to applications" }).click();
  await expect(page.locator("#shortcut-result")).toHaveText("Raiker is in your applications.");
  await expect(page.getByRole("button", { name: "Add to applications" })).toBeHidden();
  expect(readFileSync(file("shortcut"), "utf-8")).toBe("desktop install");
  await shot("4-in-applications");

  // Open starts the window again as raiker-app would, and this one goes.
  const relaunched = await app.evaluate(({ app: shell }) => {
    const seen: string[][] = [];
    shell.relaunch = (options) => { seen.push(options?.args ?? []); };
    shell.quit = () => {};
    (globalThis as Record<string, unknown>).seen = seen;
    return seen.length;
  });
  expect(relaunched).toBe(0);
  await page.getByRole("button", { name: "Open Raiker" }).click();
  await expect.poll(() => app.evaluate(() => (globalThis as Record<string, unknown>).seen)).toEqual([
    [join(SHELL_DIR), "--raiker-url", expect.stringMatching(/^http:\/\/127\.0\.0\.1:\d+\/$/)],
  ]);
  await app.evaluate(({ app: shell }) => shell.exit(0));
});
