import { expect, test } from "@playwright/test";
import {
  checkModelReady, chooseModelForTurn, connectHostedProvider, hostedProviderCard,
  keepOffered, openModelDialog, signInAsOwner,
} from "./hosted-provider";
import { modelName } from "../src/lib/modelPresentation";
import { captureElement } from "./capture";

const source = process.env.RAIKER_POLISH_SOURCE;
const destination = process.env.RAIKER_POLISH_DESTINATION;
const noticeHost = process.env.RAIKER_POLISH_NOTICE;
const providerHost = process.env.RAIKER_LIVE_BASE;
const username = "move-acceptance-owner";
const password = "disposable-test-password-26";
const passphrase = "disposable portable file passphrase";

test("portable move opens in a fresh Raiker and carries the account and project", async ({ request, page }) => {
  test.skip(!source || !destination, "Requires two disposable live Raiker hosts.");
  const registered = await request.post(`${source}/api/auth/register`, { data: { username, password } });
  expect(registered.ok()).toBe(true);
  const headers = { Authorization: `Bearer ${(await registered.json()).token}` };
  const project = await request.post(`${source}/api/projects`, {
    headers, data: { name: "Portable acceptance project", create_folder: false },
  });
  expect(project.ok()).toBe(true);
  const elevated = await request.post(`${source}/api/auth/elevate`, { headers, data: { password } });
  expect(elevated.ok()).toBe(true);
  const exported = await request.post(`${source}/api/move/export`, {
    headers: { Authorization: `Bearer ${(await elevated.json()).token}` },
    data: { passphrase },
  });
  expect(exported.ok()).toBe(true);
  const bytes = await exported.body();

  await page.goto(destination!);
  await page.getByTestId("move-import-open").click();
  await page.getByLabel("Move file", { exact: true }).setInputFiles({
    name: "portable-acceptance.raikermove", mimeType: "application/octet-stream", buffer: bytes,
  });
  await page.getByLabel("Passphrase").fill("an incorrect passphrase");
  await page.getByRole("button", { name: "Open and move in" }).click();
  await expect(page.getByRole("alert")).toContainText("That passphrase does not open this file");
  await expect(page.getByLabel("Passphrase")).toHaveValue("");
  await page.getByLabel("Passphrase").fill(passphrase);
  await page.getByRole("button", { name: "Open and move in" }).click();
  await expect(page.getByTestId("move-imported")).toContainText("reconnect your providers in Models");
  await captureElement(page.getByTestId("move-imported"), "../../output/playwright/review-portable-move-evidence/imported.png");
  await page.getByLabel("Username").fill(username);
  await page.getByLabel("Password", { exact: true }).fill(password);
  const signedIn = page.waitForResponse(response => new URL(response.url()).pathname === "/api/auth/login" && response.ok());
  await page.getByRole("button", { name: "Unlock Raiker", exact: true }).click();
  const signedInHeaders = { Authorization: `Bearer ${(await (await signedIn).json()).token}` };
  const projects = await request.get(`${destination}/api/projects`, { headers: signedInHeaders });
  expect(projects.ok()).toBe(true);
  expect((await projects.json()).projects).toEqual(expect.arrayContaining([expect.objectContaining({ name: "Portable acceptance project" })]));
});

test("desktop test notice receives a real browser display confirmation", async ({ request, page, context }) => {
  test.skip(!noticeHost, "Requires a disposable live Raiker host and a desktop notification service.");
  await context.grantPermissions(["notifications"], { origin: noticeHost });
  const registered = await request.post(`${noticeHost}/api/auth/register`, { data: { username, password } });
  expect(registered.ok()).toBe(true);
  const headers = { Authorization: `Bearer ${(await registered.json()).token}` };
  const current = await request.get(`${noticeHost}/api/settings`, { headers });
  expect(current.ok()).toBe(true);
  const saved = await request.put(`${noticeHost}/api/settings`, {
    headers,
    data: { settings: { "notification.desktop": true }, expected_revision: (await current.json()).revision },
  });
  expect(saved.ok()).toBe(true);

  await signInAsOwner(page, noticeHost!, { user: username, password });
  await page.goto(`${noticeHost}/#/settings?tab=notification`);
  await expect(page.getByLabel("Alert me outside Raiker")).toBeChecked();
  await page.getByRole("button", { name: "Test desktop delivery" }).click();
  await expect(page.getByTestId("test-notice-result")).toContainText("The browser reported showing the desktop notification.");
});

for (const entry of [
  { provider: "Anthropic", key: process.env.RAIKER_LIVE_ANTHROPIC_KEY, model: "claude-haiku-4-5-20251001" },
  { provider: "OpenAI", key: process.env.RAIKER_LIVE_OPENAI_KEY, model: "gpt-4o-mini" },
  { provider: "OpenRouter", key: process.env.RAIKER_LIVE_OPENROUTER_KEY, model: "openai/gpt-4.1-mini" },
]) {
  test(`hosted provider acceptance: ${entry.provider} answers a Chat prompt`, async ({ page }) => {
    test.skip(!providerHost || !entry.key, "Requires a disposable host and an authorized provider key.");
    test.setTimeout(150_000);
    await signInAsOwner(page, providerHost!);
    const card = await connectHostedProvider(page, providerHost!, entry.provider, `${entry.provider} API key`, entry.key!);
    const picker = await openModelDialog(page, card);
    const custom = picker.getByRole("textbox", { name: "Custom model name" });
    if (await custom.isVisible()) {
      await custom.fill(entry.model);
      await picker.getByRole("button", { name: "Use model", exact: true }).click();
    } else {
      await keepOffered(picker, entry.model);
    }
    await expect(picker).toBeHidden();
    await checkModelReady(page, await hostedProviderCard(page, providerHost!, entry.provider));
    await page.goto(`${providerHost}/#/new-chat`);
    const names = [entry.model, modelName(entry.model)].map(name => name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
    await chooseModelForTurn(page, new RegExp(names.join("|"), "i"));
    await page.getByLabel("Prompt", { exact: true }).fill("Reply with exactly these two words and nothing else: verification complete");
    await page.getByRole("button", { name: "Send", exact: true }).click();
    const answer = page.locator(".message-bubble-raiker").last();
    await expect(answer).toContainText(/verification complete/i, { timeout: 45_000 });
    await captureElement(answer, `../../output/playwright/hosted-provider-acceptance/${entry.provider.toLowerCase()}-answer.png`);
  });
}
