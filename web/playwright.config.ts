import { defineConfig } from "@playwright/test";

// Some environments ship a pre-installed Chromium whose build number does not
// match the one this @playwright/test version would download. Setting
// PLAYWRIGHT_CHROMIUM_EXECUTABLE points the runner at that browser instead of
// failing with "Executable doesn't exist". Unset — the normal case — Playwright
// resolves its own managed browser exactly as before.
const executablePath = process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE;

// Test projects with different host requirements, selected by filename:
//
// * `mocked` needs `npm run build` and nothing else. Every response comes from a
//   fixture, so it is deterministic and belongs in CI. A redesign that outruns
//   it now fails a pull request instead of rotting unnoticed.
// * `live` drives a running `raiker-web` holding real provider credentials. It
//   is the evidence behind the FIXED-* entries in docs/plans/FIXED_ITEMS.md and
//   is deliberately a local, credentialled run — CI has no key and must not
//   pretend the scenario passed.
// * `smoke` drives a disposable host without model credentials. The Python
//   smoke launcher manages that host separately from Playwright.
// * `recovery` drives a disposable host whose models can be stopped, started and
//   made to fail. scripts/build_recovery.py manages both.
//
// **The convention: a spec whose filename contains `live` needs a real host.**
// Match live anywhere in the spec's filename, including live-end-to-end.spec.ts.
// Helpers such as live.ts must remain importable by specs.
const LIVE = /(?:^|[\\/])[^\\/]*live[^\\/]*\.spec\.ts$/;
const SMOKE = /(?:^|[\\/])host-smoke\.spec\.ts$/;
const RECOVERY = /(?:^|[\\/])(?:build-recovery|workspace-tour|signal-setup|sidebar-live|local-model-pick|toolsets-memory)\.spec\.ts$/;

export default defineConfig({
  testDir: "./e2e",
  // Anchored at the repository root, which is one level above this file.
  // It said `../../` while the app lived at `apps/web`; the move to `web/`
  // left it pointing outside the repository, next to the captures that went
  // the same way (see `e2e/capture.ts`).
  outputDir: "../output/playwright/results",
  use: {
    viewport: { width: 1440, height: 1000 },
    colorScheme: "light",
    ...(executablePath ? { launchOptions: { executablePath } } : {}),
  },
  projects: [
    { name: "mocked", testIgnore: [LIVE, SMOKE, RECOVERY] },
    { name: "live", testMatch: LIVE, testIgnore: RECOVERY },
    { name: "smoke", testMatch: SMOKE },
    { name: "recovery", testMatch: RECOVERY, use: { actionTimeout: 15_000 } },
  ],
});
