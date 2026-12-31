// SPDX-License-Identifier: Apache-2.0
import assert from "node:assert/strict";
import { chmodSync, existsSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";

import { isLoopbackNetworkRequest } from "../src/network";
import { isRaikerHealth, openTunnel, parsePort, parseTarget, plainSshError, REMOTE_CHANNELS, tunnelArguments } from "../src/remote";

const NEVER = new AbortController().signal;
const ROOT = join(__dirname, "..", "..");

test("only a plain SSH destination is accepted, never an option or a command", () => {
  for (const good of ["raiker-vps", "me@10.0.0.4", "me@host.example.org", " studio "]) assert.equal(parseTarget(good), good.trim());
  for (const bad of ["", "-oProxyCommand=calc", "me@-oProxyCommand=x", "host; rm -rf /", "a b", "ssh://host", "host:22", "$(x)", "me@@host", "a\nb", null, 4]) {
    assert.equal(parseTarget(bad), null, String(bad));
  }
  assert.equal(parsePort("8765"), 8765);
  for (const bad of ["0", "70000", "80a", "", "-1", null]) assert.equal(parsePort(bad), null, String(bad));
});

test("ssh never prompts, never trusts a new host key, and forwards only to this computer", () => {
  const args = tunnelArguments("me@host", 5001, 8765);
  for (const option of ["BatchMode=yes", "StrictHostKeyChecking=yes", "ExitOnForwardFailure=yes"]) assert.ok(args.includes(option), option);
  assert.ok(args.includes("localhost:5001:127.0.0.1:8765"));
  assert.deepEqual(args.slice(-2), ["--", "me@host"]);
  assert.equal(isLoopbackNetworkRequest("http://localhost:5001/"), true);
});

test("the page's preload repeats the shell's channels", () => {
  const preload = readFileSync(join(ROOT, "src", "remotePreload.ts"), "utf-8");
  for (const channel of Object.values(REMOTE_CHANNELS)) assert.ok(preload.includes(`"${channel}"`), channel);
});

test("ssh's refusals are said in words", () => {
  assert.match(plainSshError("Host key verification failed."), /identity/);
  assert.match(plainSshError("me@host: Permission denied (publickey)."), /keys/);
  assert.match(plainSshError("ssh: Could not resolve hostname nope"), /No computer/);
});

test("a tunnel resolves once Raiker answers through it and ends when closed", { skip: process.platform === "win32" }, async () => {
  const dir = mkdtempSync(join(tmpdir(), "raiker-remote-"));
  const fake = join(dir, "ssh");
  // Stands in for ssh: serves the forwarded local port itself.
  writeFileSync(fake, `#!${process.execPath}
const forward = process.argv[process.argv.indexOf("-L") + 1].split(":");
require("node:http").createServer((_q, r) => { r.setHeader("content-type", "application/json"); r.end('{"app":"raiker","status":"degraded","store":"unavailable"}'); }).listen(Number(forward[1]), "localhost");
`);
  chmodSync(fake, 0o755);
  const tunnel = await openTunnel("me@host", 8765, NEVER, fake, 10_000);
  assert.match(tunnel.url, /^http:\/\/localhost:\d+\/$/);
  tunnel.close();
  await tunnel.ended;

  const refusing = join(dir, "ssh-refuses");
  writeFileSync(refusing, "#!/bin/sh\necho 'Permission denied (publickey).' >&2\nexit 255\n");
  chmodSync(refusing, 0o755);
  await assert.rejects(openTunnel("me@host", 8765, NEVER, refusing, 5000), /keys/);
});

test("only Raiker's own health answer counts, degraded or not, from this version or an older one", () => {
  for (const good of [
    { app: "raiker", status: "ok", store: "ok" },
    { app: "raiker", status: "degraded", store: "unavailable", reason: "store_open_failed" },
    { status: "ok", store: "ok" },
  ]) assert.equal(isRaikerHealth(good), true, JSON.stringify(good));
  for (const bad of [
    { status: "ok" }, { status: "up", store: "ok" }, { status: 200, store: "ok" },
    { app: "other", status: "ok", store: "ok" }, { status: "ok", store: {} }, ["status"], "ok", null,
  ]) assert.equal(isRaikerHealth(bad), false, JSON.stringify(bad));
});

test("another program's answer is not taken for Raiker", { skip: process.platform === "win32" }, async () => {
  const fake = join(mkdtempSync(join(tmpdir(), "raiker-remote-")), "ssh");
  writeFileSync(fake, `#!${process.execPath}
const forward = process.argv[process.argv.indexOf("-L") + 1].split(":");
require("node:http").createServer((_q, r) => r.end('{"status":"ok"}')).listen(Number(forward[1]), "localhost");
`);
  chmodSync(fake, 0o755);
  await assert.rejects(openTunnel("me@host", 8765, NEVER, fake, 1_500), /no Raiker answered/);
});

test("closing the page while ssh is starting ends that ssh, and a new attempt is its own", { skip: process.platform === "win32" }, async () => {
  const dir = mkdtempSync(join(tmpdir(), "raiker-remote-"));
  const pid = join(dir, "pid");
  const slow = join(dir, "ssh-slow");
  writeFileSync(slow, `#!${process.execPath}
require("node:fs").writeFileSync(${JSON.stringify(pid)}, String(process.pid));
setInterval(() => {}, 1000);
`);
  chmodSync(slow, 0o755);
  const closed = new AbortController();
  const attempt = openTunnel("me@host", 8765, closed.signal, slow, 20_000);
  while (!existsSync(pid) || readFileSync(pid, "utf-8") === "") await new Promise((resolve) => setTimeout(resolve, 20));
  closed.abort();
  await assert.rejects(attempt, { name: "AbortError" });
  const child = Number(readFileSync(pid, "utf-8"));
  for (let tries = 0; tries < 100; tries++) {
    try { process.kill(child, 0); } catch { break; }
    await new Promise((resolve) => setTimeout(resolve, 20));
  }
  assert.throws(() => process.kill(child, 0), /ESRCH/);
  await assert.rejects(openTunnel("me@host", 8765, closed.signal, slow, 20_000), { name: "AbortError" });
});
