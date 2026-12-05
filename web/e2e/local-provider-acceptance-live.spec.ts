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
    const receipt = page.waitForResponse(response => new URL(response.url()).pathname.endsWith("/receipt") && response.ok(), { timeout: 90_000 }).catch(() => null);
    await page.getByRole("button", { name: "Send", exact: true }).click();
    const check = page.getByRole("dialog").getByRole("button", { name: "Check again", exact: true });
    const answer = page.locator(".message-bubble-raiker").last();
    await expect(check.or(answer)).toBeVisible({ timeout: 60_000 });
    if (await check.isVisible()) await check.click();
    await expect(answer).toContainText(/local verification complete/i, { timeout: 90_000 });
    const confirmed = await receipt;
    expect(confirmed).not.toBeNull();
    expect(await confirmed!.json()).toMatchObject({ provider, model, local: true, fallback: null });
    await captureElement(answer, `../../output/playwright/local-provider-acceptance/${provider}-confirmed-answer.png`);
  });
}
