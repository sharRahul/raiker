import { expect, test } from "@playwright/test";
import { chooseModelForTurn, keepModelAvailable, signInAsOwner } from "./hosted-provider";
import { modelName } from "../src/lib/modelPresentation";
import { captureElement } from "./capture";

const base = process.env.RAIKER_LOCAL_ACCEPTANCE_BASE;

for (const { runtime, provider, model } of [
  { runtime: "Ollama", provider: "ollama", model: process.env.RAIKER_LOCAL_ACCEPTANCE_OLLAMA },
  { runtime: "LM Studio", provider: "lm-studio", model: process.env.RAIKER_LOCAL_ACCEPTANCE_LM_STUDIO },
]) {
  test(`${runtime} answers a real local Chat turn`, async ({ page }) => {
    test.skip(!base || !model, "Requires a disposable host and an installed local model.");
    test.setTimeout(180_000);
    await signInAsOwner(page, base!, { user: "local-acceptance-owner", password: "disposable-local-test-26" });
    await page.goto(`${base}/#/models?tab=add&source=local`);
    const row = page.locator(".local-row").filter({ has: page.getByRole("heading", { name: runtime, exact: true }) }).first();
    await expect(row).toBeVisible();
    const select = row.getByRole("button", { name: "Select", exact: true });
    if (await select.isVisible()) await select.click();
    await keepModelAvailable(page, row, model!);
    await page.goto(`${base}/#/new-chat`);
    const labels = [model!, modelName(model!)].map(name => name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
    await chooseModelForTurn(page, new RegExp(labels.join("|"), "i"));
    await page.getByLabel("Prompt", { exact: true }).fill("Reply with exactly these words: local verification complete");
    const stream = page.waitForResponse(response => new URL(response.url()).pathname === "/api/prompts/stream" && response.ok(), { timeout: 120_000 });
    await page.getByRole("button", { name: "Send", exact: true }).click();
    const check = page.getByRole("dialog").getByRole("button", { name: "Check again", exact: true });
    const answer = page.locator(".message-bubble-raiker").last();
    await expect(check.or(answer)).toBeVisible({ timeout: 60_000 });
    if (await check.isVisible()) await check.click();
    await expect(answer).toContainText(/local verification complete/i, { timeout: 90_000 });
    // Chat shows a receipt only under a turn with tools, sources or an approval,
    // so this plain answer's receipt is read from the host directly.
    const events = await (await stream).text();
    const sessionId = events.match(/"session_id":\s*"([^"]+)"/)?.[1];
    const turnId = events.match(/"turn_id":\s*"([^"]+)"/)?.[1];
    expect(sessionId).toBeTruthy();
    expect(turnId).toBeTruthy();
    const receipt = await page.evaluate(async path => {
      const response = await fetch(path, { credentials: "same-origin" });
      return { status: response.status, body: await response.json() };
    }, `/api/sessions/${sessionId}/turns/${turnId}/receipt`);
    expect(receipt.status).toBe(200);
    expect(receipt.body).toMatchObject({ provider, model, local: true, fallback: null });
    await captureElement(answer, `../../output/playwright/local-provider-acceptance/${provider}-confirmed-answer.png`);
  });
}
