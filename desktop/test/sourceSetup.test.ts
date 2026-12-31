// SPDX-License-Identifier: Apache-2.0
import assert from "node:assert/strict";
import { existsSync, mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";

import { parseShellArgs } from "../src/args";
import { SetupStageError } from "../src/setup";
import { addShortcut, checkoutHost, defaultInstallCommand, parseInstallEvent, runInstall, type InstallEvent } from "../src/sourceSetup";

function installer(body: string): string[] {
  const script = join(mkdtempSync(join(tmpdir(), "raiker-install-")), "install.js");
  writeFileSync(script, `const say = (event) => console.log(JSON.stringify(event));\n${body}`);
  return [process.execPath, script];
}

test("adding Raiker to the applications menu says whether it worked, and why not", async () => {
  const command = installer('console.log(process.argv.slice(2).join(" ")); if (process.argv.includes("--fail")) process.exit(1);');
  assert.deepEqual(await addShortcut(command), { ok: true, said: "desktop install" });
  assert.deepEqual(await addShortcut([...command, "--fail"]), { ok: false, said: "--fail desktop install" });
  assert.equal((await addShortcut([join(tmpdir(), "no-such-raiker")])).ok, false);
});

test("the installer's lines are read strictly, and anything else is log text", () => {
  assert.deepEqual(parseInstallEvent('{"type":"stage","id":"install-1","state":"done"}'), { type: "stage", id: "install-1", state: "done", detail: "" });
  for (const line of ["npm warn", "[1]", "null", '{"type":"stage","state":"odd"}', '{"type":"open"}']) {
    assert.deepEqual(parseInstallEvent(line), { type: "log", line });
  }
});

test("an installation reports its steps and ends with its notes", async () => {
  const events: InstallEvent[] = [];
  const run = runInstall(installer(`
    say({ type: "manifest", stages: [{ id: "install-1", title: "Web build" }] });
    say({ type: "activity", id: "install-1", line: "transforming" });
    console.error("a warning");
    say({ type: "complete", notes: [{ label: "Sandbox runner", text: "Install Rust." }] });`), (event) => events.push(event));
  assert.deepEqual(await run.finished, [{ label: "Sandbox runner", text: "Install Rust." }]);
  assert.deepEqual(events.filter((event) => event.type !== "log").map((event) => event.type), ["manifest", "activity"]);
  assert.ok(events.some((event) => event.type === "log" && event.line === "a warning"));
});

test("a failed installation keeps the installer's own reason", async () => {
  const run = runInstall(installer('say({ type: "failed", cause: "The web build failed.", detail: "line 1" }); process.exitCode = 1;'), () => {});
  await assert.rejects(run.finished, (error: unknown) =>
    error instanceof SetupStageError && error.plain === "The web build failed." && error.message === "line 1");
});

test("an installer that ends early is a failure, even with exit code 0", async () => {
  await assert.rejects(runInstall(installer(""), () => {}).finished, /ended with code 0/);
  await assert.rejects(runInstall([join(tmpdir(), "no-such-installer")], () => {}).finished, SetupStageError);
});

test("stopping an installation stops what it started", { skip: process.platform === "win32" }, async () => {
  let started: (pid: number) => void;
  const pid = new Promise<number>((resolve) => { started = resolve; });
  const run = runInstall(installer(`
    const child = require("child_process").spawn(process.execPath, ["-e", "setInterval(() => {}, 1000)"]);
    say({ type: "log", line: String(child.pid) }); setInterval(() => {}, 1000);`),
    (event) => { if (event.type === "log") started(Number(event.line)); });
  const grandchild = await pid;
  run.stop();
  await assert.rejects(run.finished);
  for (let tries = 0; tries < 50; tries += 1) {
    try { process.kill(grandchild, 0); } catch { return; }
    await new Promise((resolve) => setTimeout(resolve, 100));
  }
  assert.fail("the installer's own child is still running");
});

test("setup-raiker's arguments are read, and only from the command line", () => {
  const args = parseShellArgs(["app", "--raiker-setup-command", '["python","setup.py"]', "--raiker-setup-opened", "/tmp/opened"], {});
  assert.deepEqual([args.setupCommand, args.setupOpened], [["python", "setup.py"], "/tmp/opened"]);
  const none = parseShellArgs([], { RAIKER_SETUP_COMMAND: '["python"]' });
  assert.deepEqual([none.setupCommand, none.setupOpened], [null, null]);
});

test("a checkout names its own installer and host", () => {
  const root = join(__dirname, "..", "..", "..");
  const command = defaultInstallCommand(root, process.platform);
  assert.ok(command !== null && existsSync(command[command.length - 2]));
  assert.equal(defaultInstallCommand(tmpdir(), process.platform), null);
  assert.match(checkoutHost("/r", "linux"), /\.venv.bin.raiker-app$/);
});
