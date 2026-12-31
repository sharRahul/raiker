/**
 * One named local model, and the providers that connect with a key, on a
 * disposable host started by scripts/build_recovery.py.
 *
 * Every answer about this machine's memory, disk and models is stubbed, so
 * nothing is downloaded and the owner's own models are not touched.
 */
import { expect, test, type Page } from "@playwright/test";
import { join } from "node:path";
import { signInAsOwner } from "./hosted-provider";

const BASE = process.env.RAIKER_RECOVERY_BASE ?? "";
const OWNER = { user: "RecoveryOwner", password: process.env.RAIKER_RECOVERY_PASSWORD ?? "" };
const SHOTS = process.env.RAIKER_RECOVERY_SHOTS ?? "";
const TAG = "qwen3.5:9b-q4_K_M";
const PROFILE = "ollama-local-openai-compatible";

test.setTimeout(90_000);

const shot = async (page: Page, name: string) => { if (SHOTS) await page.screenshot({ path: join(SHOTS, `${name}.png`) }); };

const pick = (over: Record<string, unknown> = {}) => ({
  state: "ready", profile_id: PROFILE, installed_model: null,
  memory_bytes: 16 * 1024 ** 3, free_bytes: 90_000_000_000, needed_bytes: 8_698_309_198,
  pick: {
    model: TAG, name: "Qwen3.5 9B", parameters: "9B", download_bytes: 6_550_825_550,
    min_memory_gb: 16, source: "https://ollama.com/library/qwen3.5/tags",
  },
  ...over,
});
const operation = (state: string, progress: number | null) => ({
  operation_id: "op-e2e", kind: "pull", target: TAG, state, progress_percent: progress, error_code: null,
  created_at: "2026-12-29T00:00:00Z", updated_at: "2026-12-29T00:00:00Z",
});

test.beforeEach(async ({ page }) => {
  if (!BASE) throw new Error("Start this with python scripts/build_recovery.py");
  await signInAsOwner(page, BASE, OWNER);
});

for (const colorScheme of ["light", "dark"] as const) {
  test(`the recommended model downloads, is tested and becomes the default (${colorScheme})`, async ({ page }) => {
    let current = operation("running", 40);
    let started = false;
    const calls: string[] = [];
    await page.route("**/api/local-model-pick", (route) => route.fulfill({ json: pick() }));
    await page.route("**/api/model-operations", (route) => route.fulfill({ json: { items: started ? [current] : [] } }));
    await page.route("**/api/ollama/pull", (route) => { started = true; calls.push("pull"); return route.fulfill({ json: current }); });
    await page.route("**/api/model-readiness/check", (route) => { calls.push("check"); return route.fulfill({ json: { ready: true, summary: "Ready", remediation: "" } }); });
    await page.route("**/capability-check*", (route) => { calls.push("test"); return route.fulfill({ json: { reachable: true, chat: true } }); });
    await page.route("**/api/model-selection", (route) => {
      if (route.request().method() === "GET") return route.continue();
      calls.push("select");
      return route.fulfill({ json: { profile_id: PROFILE, model: TAG } });
    });

    await page.emulateMedia({ colorScheme });
    await page.goto(`${BASE}/#/models?tab=add&source=local`);
    const card = page.getByTestId("local-model-pick");
    await expect(card).toContainText(TAG);
    await expect(card).toContainText("6.6 GB");
    expect(calls).toEqual([]);
    await shot(page, `local-pick-ready-${colorScheme}`);
    await card.getByRole("button", { name: "Download Qwen3.5 9B" }).click();
    await expect(card.getByText("Downloading 40%")).toBeVisible();
    await expect(card.getByRole("button", { name: "Cancel" })).toBeVisible();
    await shot(page, `local-pick-downloading-${colorScheme}`);
    current = operation("complete", 100);
    await expect(card).toContainText("is your default model", { timeout: 15_000 });
    expect(calls).toEqual(["pull", "check", "test", "select"]);
    await shot(page, `local-pick-done-${colorScheme}`);
  });
}

test("a computer with too little memory or disk is told so", async ({ page }) => {
  let answer = pick({ state: "no_disk", free_bytes: 3_000_000_000 });
  await page.route("**/api/local-model-pick", (route) => route.fulfill({ json: answer }));
  await page.goto(`${BASE}/#/models?tab=add&source=local`);
  const card = page.getByTestId("local-model-pick");
  await expect(card).toContainText("not enough free disk space");
  await expect(card.getByRole("button", { name: /^Download/ })).toHaveCount(0);
  await shot(page, "local-pick-no-disk");
  answer = pick({ state: "no_fit", pick: null, memory_bytes: 4 * 1024 ** 3 });
  await page.reload();
  await expect(card).toContainText("No recommended model fits this computer");
  await shot(page, "local-pick-no-fit");
});

test("the key-based providers are listed under an account", async ({ page }) => {
  await page.goto(`${BASE}/#/models?tab=add&source=account`);
  for (const name of ["Z.ai", "Moonshot AI", "Qwen", "MiniMax", "Perplexity"]) {
    await expect(page.getByRole("dialog").getByRole("button", { name: new RegExp(`^${name} `) })).toBeVisible({ timeout: 15_000 });
  }
  await shot(page, "providers-account");
});
