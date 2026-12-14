/**
 * 2026-12-14 — a failure screen names the command that fixes it, ready to copy,
 * instead of describing it in prose. Only commands that exist in this install:
 * `raiker-app` (pyproject `[project.scripts]`) and the host's own health route.
 */
export interface FixCommand {
  /** What running it does, in plain words. */
  label: string;
  command: string;
}

function isWindows(): boolean {
  if (typeof navigator === "undefined") return false;
  const data = (navigator as { userAgentData?: { platform?: string } }).userAgentData;
  return /win/i.test(data?.platform ?? navigator.platform ?? navigator.userAgent ?? "");
}

/** The steps for "this page cannot reach Raiker", for the computer it runs on. */
export function unreachableFixCommands(origin: string, windows = isWindows()): FixCommand[] {
  const health = `${origin.replace(/\/$/, "")}/api/health`;
  return [
    {
      label: "Check whether Raiker answers at this address",
      command: windows ? `Invoke-RestMethod ${health}` : `curl -fsS ${health}`,
    },
    { label: "Start Raiker if it is not running", command: "raiker-app" },
  ];
}
