// SPDX-License-Identifier: Apache-2.0
/**
 * Raiker on another computer, reached through the owner's own SSH.
 *
 * The window may only load loopback addresses, and this keeps that rule: `ssh`
 * forwards a port on this computer to the other Raiker's local listener, and
 * the window opens that port. Nothing on the other computer is exposed, and
 * the shell never handles a password or a key. `BatchMode` makes ssh fail
 * instead of asking, and an unknown host key is refused, so the owner connects
 * once in a terminal first.
 *
 * The window uses `localhost` where this computer's own Raiker uses
 * `127.0.0.1`: a browser shares cookies between ports of one host name, and two
 * Raikers must not overwrite each other's sign-in.
 */
import { spawn } from "node:child_process";
import { createServer } from "node:net";

export const REMOTE_CHANNELS = { connect: "raiker-remote:connect", state: "raiker-remote:state" } as const;
export const DEFAULT_REMOTE_PORT = 8765;

/** `user@host`, a host name, an IPv4 address or an alias from the owner's SSH config. */
export function parseTarget(raw: unknown): string | null {
  if (typeof raw !== "string") return null;
  const target = raw.trim();
  // The first character rules out an ssh option; the rest hold no separators.
  return target.length <= 255 && /^(?:[A-Za-z0-9_][\w.-]*@)?[A-Za-z0-9][\w.-]*$/.test(target) ? target : null;
}

export function parsePort(raw: unknown): number | null {
  const port = typeof raw === "string" && /^\d{1,5}$/.test(raw.trim()) ? Number(raw) : raw;
  return typeof port === "number" && Number.isInteger(port) && port >= 1 && port <= 65535 ? port : null;
}

export function tunnelArguments(target: string, localPort: number, remotePort: number): string[] {
  return [
    "-N", "-T",
    "-o", "BatchMode=yes",
    "-o", "StrictHostKeyChecking=yes",
    "-o", "ExitOnForwardFailure=yes",
    "-o", "ConnectTimeout=15",
    "-o", "ServerAliveInterval=15",
    "-o", "ServerAliveCountMax=3",
    "-L", `localhost:${localPort}:127.0.0.1:${remotePort}`,
    "--", target,
  ];
}

/** ssh's own error, in words the owner can act on. */
export function plainSshError(stderr: string): string {
  if (/host key verification failed|REMOTE HOST IDENTIFICATION/i.test(stderr)) {
    return "This computer has not confirmed that one's identity, or it changed. Connect once in a terminal with ssh, check the fingerprint, then try again.";
  }
  if (/permission denied/i.test(stderr)) {
    return "SSH refused the sign-in. Raiker uses your SSH keys and never asks for a password: check that ssh works in a terminal without one.";
  }
  if (/could not resolve|name or service not known|nodename nor servname/i.test(stderr)) {
    return "No computer was found with that name.";
  }
  if (/timed out|connection refused|no route to host|unreachable/i.test(stderr)) {
    return "That computer did not answer. Check that it is on and accepts SSH.";
  }
  return "SSH could not connect. Try the same address in a terminal to see why.";
}

export interface Tunnel {
  url: string;
  close: () => void;
  /** Resolves when the connection ends, whoever ended it. */
  ended: Promise<void>;
}

function freePort(): Promise<number> {
  return new Promise((resolve, reject) => {
    const server = createServer();
    server.once("error", reject);
    server.listen(0, "127.0.0.1", () => {
      const address = server.address();
      server.close(() => (typeof address === "object" && address !== null ? resolve(address.port) : reject(new Error("no port"))));
    });
  });
}

/** Raiker's health answer. A degraded one counts: its window says what is wrong. */
export function isRaikerHealth(body: unknown): boolean {
  if (typeof body !== "object" || body === null) return false;
  const health = body as Record<string, unknown>;
  // Hosts from before `app` existed do not send it, so its absence is accepted.
  if (health.app !== undefined && health.app !== "raiker") return false;
  return (health.status === "ok" || health.status === "degraded")
    && (health.store === "ok" || health.store === "unavailable");
}

async function answersAsRaiker(url: string): Promise<boolean> {
  try {
    const response = await fetch(`${url}api/health`, { redirect: "error", signal: AbortSignal.timeout(3000) });
    return response.ok && isRaikerHealth(await response.json());
  } catch {
    return false;
  }
}

/** Open the tunnel and resolve once a Raiker answers through it. Aborting ends ssh and rejects. */
export async function openTunnel(
  target: string, remotePort: number, signal: AbortSignal, command = "ssh", timeoutMs = 25_000,
): Promise<Tunnel> {
  const localPort = await freePort();
  signal.throwIfAborted();
  const child = spawn(command, tunnelArguments(target, localPort, remotePort), {
    stdio: ["ignore", "ignore", "pipe"],
    windowsHide: true,
  });
  let stderr = "";
  let running = true;
  child.stderr.on("data", (chunk: Buffer) => { stderr = (stderr + chunk.toString("utf-8")).slice(-4000); });
  const ended = new Promise<void>((resolve) => {
    child.once("error", (error) => { stderr += error.message; running = false; resolve(); });
    child.once("exit", () => { running = false; resolve(); });
  });
  const stop = () => void child.kill();
  signal.addEventListener("abort", stop, { once: true });
  const url = `http://localhost:${localPort}/`;
  const deadline = Date.now() + timeoutMs;
  while (running && !signal.aborted && Date.now() < deadline) {
    if (await answersAsRaiker(url)) {
      if (signal.aborted) break;
      signal.removeEventListener("abort", stop);
      return { url, close: stop, ended };
    }
    await Promise.race([ended, new Promise((resolve) => setTimeout(resolve, 300))]);
  }
  const connected = running;
  signal.removeEventListener("abort", stop);
  child.kill();
  signal.throwIfAborted();
  throw new Error(connected
    ? `Connected, but no Raiker answered on port ${remotePort} there. Check that it is running.`
    : plainSshError(stderr));
}
