// SPDX-License-Identifier: Apache-2.0
/**
 * Installing a source checkout from the Setup window.
 *
 * `scripts/setup_raiker.py` stays the only installer. In a terminal it draws its
 * own progress; here it runs with `--events` and prints one JSON object per
 * line, which the Setup page draws as its first steps. The steps every install
 * ends with — check this computer, start Raiker, verify — follow (`main.ts`).
 *
 * `setup-raiker` first installs what this window itself needs, opens it with
 * `--raiker-setup-command`, and waits for `--raiker-setup-opened` to appear: a
 * window that cannot open must leave setup running in the terminal.
 *
 * Everything here is free of Electron so `test/sourceSetup.test.ts` can run it.
 */
import { spawn, spawnSync, type ChildProcess } from "node:child_process";
import { existsSync } from "node:fs";
import { join } from "node:path";
import { createInterface } from "node:readline";

import { SetupStageError } from "./setup";

export interface Stage {
  id: string;
  title: string;
}

export interface Note {
  label: string;
  text: string;
}

export type InstallEvent =
  | { type: "manifest"; stages: Stage[] }
  | { type: "stage"; id: string; state: "running" | "done" | "skipped" | "failed"; detail: string }
  | { type: "activity"; id: string; line: string }
  | { type: "log"; line: string }
  | { type: "failed"; cause: string; detail: string }
  | { type: "complete"; notes: Note[] };

const STAGE_STATES: readonly unknown[] = ["running", "done", "skipped", "failed"];
const text = (value: unknown): string => (typeof value === "string" ? value : "");

function records(value: unknown): Record<string, unknown>[] {
  return Array.isArray(value)
    ? value.filter((item): item is Record<string, unknown> => typeof item === "object" && item !== null)
    : [];
}

/** One line of the installer's output. Anything that is not an event is log text. */
export function parseInstallEvent(line: string): InstallEvent {
  const log: InstallEvent = { type: "log", line };
  let value: unknown;
  try {
    value = JSON.parse(line);
  } catch {
    return log;
  }
  const [event] = records([value]);
  if (event === undefined) return log;
  switch (event.type) {
    case "manifest":
      return { type: "manifest", stages: records(event.stages).map((item) => ({ id: text(item.id), title: text(item.title) })) };
    case "stage":
      if (!STAGE_STATES.includes(event.state)) return log;
      return { type: "stage", id: text(event.id), state: event.state as "running", detail: text(event.detail) };
    case "activity":
      return { type: "activity", id: text(event.id), line: text(event.line) };
    case "log":
      return { type: "log", line: text(event.line) };
    case "failed":
      return { type: "failed", cause: text(event.cause), detail: text(event.detail) };
    case "complete":
      return { type: "complete", notes: records(event.notes).map((item) => ({ label: text(item.label), text: text(item.text) })) };
    default:
      return log;
  }
}

/** The command that sets up the checkout at `root` when nothing named one. */
export function defaultInstallCommand(root: string, platform: NodeJS.Platform): string[] | null {
  const script = join(root, platform === "win32" ? "setup-raiker.ps1" : "setup-raiker.sh");
  if (!existsSync(script)) return null;
  return platform === "win32"
    ? ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script, "--events"]
    : ["/bin/bash", script, "--events"];
}

/** The host a finished source setup leaves in the checkout. */
export function checkoutHost(root: string, platform: NodeJS.Platform): string {
  return platform === "win32" ? join(root, ".venv", "Scripts", "raiker-app.exe") : join(root, ".venv", "bin", "raiker-app");
}

/**
 * Add Raiker to this account's applications menu, as `raiker-app desktop install`
 * does in a terminal. Resolves with whether it is there now, and what was said.
 */
export function addShortcut(host: string[]): Promise<{ ok: boolean; said: string }> {
  return new Promise((resolve) => {
    const child = spawn(host[0], [...host.slice(1), "desktop", "install"], { stdio: ["ignore", "pipe", "pipe"], windowsHide: true });
    let said = "";
    const hear = (chunk: Buffer) => { said = (said + chunk.toString("utf-8")).slice(-2000); };
    child.stdout.on("data", hear);
    child.stderr.on("data", hear);
    child.once("error", (error) => resolve({ ok: false, said: error.message }));
    child.once("close", (code) => resolve({ ok: code === 0, said: said.trim() }));
  });
}

export interface Installation {
  /** Resolves with what the owner should know once everything is installed. */
  finished: Promise<Note[]>;
  stop(): void;
}

export function runInstall(command: string[], onEvent: (event: InstallEvent) => void): Installation {
  // Its own process group, so that stopping it also stops npm, uv and curl.
  const child = spawn(command[0], command.slice(1), {
    detached: process.platform !== "win32",
    stdio: ["ignore", "pipe", "pipe"],
    windowsHide: true,
  });
  let failure: { cause: string; detail: string } | null = null;
  let notes: Note[] | null = null;
  const tail: string[] = [];
  createInterface({ input: child.stdout }).on("line", (line) => {
    const event = parseInstallEvent(line);
    if (event.type === "failed") failure = event;
    else if (event.type === "complete") notes = event.notes;
    else onEvent(event);
  });
  createInterface({ input: child.stderr }).on("line", (line) => {
    tail.push(line);
    if (tail.length > 20) tail.shift();
    onEvent({ type: "log", line });
  });
  const finished = new Promise<Note[]>((resolve, reject) => {
    child.once("error", (error) => reject(new SetupStageError(error.message, "Setup could not be started. Run setup-raiker in a terminal instead.")));
    // `close`, not `exit`: the last events may still be in the pipe.
    child.once("close", (code) => {
      if (code === 0 && notes !== null) resolve(notes);
      else if (failure !== null) reject(new SetupStageError(failure.detail || failure.cause, failure.cause));
      else reject(new SetupStageError([`Setup ended with code ${code ?? "unknown"}.`, ...tail].join("\n"), "Setup stopped before it finished. Try again; finished steps are skipped."));
    });
  });
  return { finished, stop: () => stopTree(child) };
}

function stopTree(child: ChildProcess): void {
  if (child.pid === undefined || child.exitCode !== null || child.signalCode !== null) return;
  if (process.platform === "win32") {
    spawnSync("taskkill", ["/PID", String(child.pid), "/T", "/F"], { windowsHide: true });
    return;
  }
  try {
    process.kill(-child.pid, "SIGTERM");
  } catch {
    // It ended in the meantime.
  }
}
