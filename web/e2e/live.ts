/**
 * What every live spec used to declare for itself.
 *
 * A hundred and ten specs wrote out the host's address, seventy-nine of them
 * with no way to point it anywhere else; fifty-eight read the hosted provider key from
 * the environment under one of two names; forty-one spelled out the same pinned
 * model; and thirty-eight repeated the same five-line connect-and-pin call. Each
 * copy was right when it was written. What a copy cannot do is change once.
 *
 * These are the product-level steps and the round's fixtures, not DOM details:
 * where the host is, which key and model the round was given, connecting that
 * provider the way an owner does, and sending one turn. The steps themselves
 * stay in `hosted-provider.ts`, which already owns how the Models page works.
 *
 * A spec that is *about* a different host — a first-run instance, a second
 * port, a release build — keeps its own address, because that difference is
 * what it tests.
 */
import { expect, type Locator, type Page } from "@playwright/test";

import { chooseModelForTurn, keepModelAvailable, useHostedModel } from "./hosted-provider";
import { modelName } from "../src/lib/modelPresentation";

/** The running `raiker-web` a live round drives. */
export const LIVE_BASE = process.env.RAIKER_LIVE_BASE ?? "http://127.0.0.1:8765";

/** The hosted provider key the round was given. Read here, never written into a spec. */
export const ANTHROPIC_KEY = process.env.RAIKER_LIVE_ANTHROPIC_KEY ?? "";

/** The model a round pins unless it says otherwise. */
export const ANTHROPIC_MODEL =
  process.env.RAIKER_LIVE_ANTHROPIC_MODEL ??
  process.env.RAIKER_LIVE_MODEL ??
  "claude-haiku-4-5-20251001";

/**
 * Connect the hosted provider through Models, pin `model`, and leave it ready to answer.
 *
 * Fails first, and by name, when the round has no key: a spec that typed an
 * empty key into the dialog would fail three steps later on a readiness check,
 * reading as a provider that refused rather than a round that was not given one.
 */
/**
 * A local runtime the round may use instead of a hosted key: `ollama` or
 * `lm-studio`, with RAIKER_LIVE_LOCAL_MODEL naming an installed model. A spec
 * whose subject is the composer or the stream, not the hosted provider, then runs with no
 * credential at all.
 */
export const LOCAL_PROVIDER = process.env.RAIKER_LIVE_LOCAL_PROVIDER ?? "";
export const LOCAL_MODEL = process.env.RAIKER_LIVE_LOCAL_MODEL ?? "";
/** True when the round has some model to answer with, hosted or local. */
export const HAS_LIVE_MODEL = ANTHROPIC_KEY !== "" || (LOCAL_PROVIDER !== "" && LOCAL_MODEL !== "");

/** Select the local runtime on Models, keep `model`, and pick it for the next turn. */
export async function useLocalModel(page: Page, base: string = LIVE_BASE): Promise<Locator> {
  const runtime = LOCAL_PROVIDER === "lm-studio" ? "LM Studio" : "Ollama";
  await page.goto(`${base}/#/models?tab=add&source=local`);
  const row = page.locator(".local-row").filter({ has: page.getByRole("heading", { name: runtime, exact: true }) }).first();
  await expect(row).toBeVisible({ timeout: 30_000 });
  const select = row.getByRole("button", { name: "Select", exact: true });
  if (await select.isVisible()) await select.click();
  await keepModelAvailable(page, row, LOCAL_MODEL);
  await page.goto(`${base}/#/new-chat`);
  const labels = [LOCAL_MODEL, modelName(LOCAL_MODEL)].map((name) => name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  await chooseModelForTurn(page, new RegExp(labels.join("|"), "i"));
  // A local model has no Test button; its readiness is recorded by a first turn
  // and the composer's own "Check again". Done here so a spec's turns start ready.
  await page.getByLabel("Prompt", { exact: true }).fill("Reply with the single word: ready");
  await page.getByRole("button", { name: "Send", exact: true }).click();
  const check = page.getByRole("dialog").getByRole("button", { name: "Check again", exact: true });
  const answer = page.locator(".message-bubble-raiker").last();
  // A 9B model that has to load first can take minutes to begin its answer.
  await expect(check.or(answer)).toBeVisible({ timeout: 300_000 });
  if (await check.isVisible()) await check.click();
  await expect(answer).not.toBeEmpty({ timeout: 180_000 });
  await expect(page.locator(".md-live")).toHaveCount(0, { timeout: 180_000 });
  // Leave the page where a fresh spec expects it: an empty new conversation.
  await page.getByRole("button", { name: "New chat", exact: true }).first().click();
  await expect(page.locator(".message-bubble-raiker")).toHaveCount(0, { timeout: 30_000 });
  return row;
}

export async function useAnthropic(
  page: Page,
  base: string = LIVE_BASE,
  model: string = ANTHROPIC_MODEL,
): Promise<Locator> {
  if (ANTHROPIC_KEY === "" && LOCAL_PROVIDER !== "" && LOCAL_MODEL !== "") return useLocalModel(page, base);
  expect(ANTHROPIC_KEY, "set RAIKER_LIVE_ANTHROPIC_KEY, or RAIKER_LIVE_LOCAL_PROVIDER and RAIKER_LIVE_LOCAL_MODEL").not.toBe("");
  return useHostedModel(page, base, {
    provider: "Anthropic",
    keyLabel: "Anthropic API key",
    key: ANTHROPIC_KEY,
    model,
  });
}

/**
 * Type one message into a composer and send it.
 *
 * Returns once the send has been accepted — the composer's **Send** has been
 * pressed — not once the answer has arrived; what "answered" means differs per
 * spec, so each waits for its own evidence.
 */
export async function sendTurn(
  page: Page,
  text: string,
  composerLabel = "Message composer",
): Promise<Locator> {
  const composer = page.getByRole("group", { name: composerLabel });
  await composer.getByRole("textbox").first().fill(text);
  await composer.getByRole("button", { name: /^Send/ }).click();
  return composer;
}

/**
 * Open a composer that is resting as one line, so Tools, Context and Send can be
 * used. Filling the prompt opens it too, so a case that types first needs nothing.
 */
export async function openComposer(scope: Page | Locator): Promise<void> {
  await scope.locator("textarea.prompt-input:visible").first().click();
}

/** Open a composer's file panel the way every page offers it: **+ → Upload a file**. */
export async function openAttachPanel(scope: Page | Locator): Promise<void> {
  await scope.getByRole("button", { name: "Add to this turn" }).click();
  await scope.getByRole("menuitem", { name: /^Upload a file/ }).click();
}

/**
 * Answer the next confirmation, whichever kind it is.
 *
 * Raiker asks with its own in-app dialog now; eight older specs waited for the
 * browser's `dialog` event, which never came, and stalled before testing
 * anything. Armed before the click that asks, like `page.once("dialog")` was:
 * the in-app button is clicked when it appears, and a native confirm (still
 * used by a few desktop paths) is answered the same way.
 */
export function armConfirm(page: Page, accept = true): void {
  const buttons = page.locator("dialog.confirm-dialog .actions button");
  void (accept ? buttons.last() : buttons.first()).click({ timeout: 60_000 }).catch(() => undefined);
  page.once("dialog", (dialog) => void (accept ? dialog.accept() : dialog.dismiss()));
}
