/**
 * One Build conversation that goes wrong and is put right, without starting over.
 *
 * A file is missing, then added; the model changes; the page reloads; the model
 * service fails and stops. Each time the same conversation has to carry on with
 * the right answer and a receipt that names the right file.
 *
 * Every expected value is random and exists only in a file, so an answer that
 * holds it proves a read. Where the prompt asks for only the value, the whole
 * answer is compared.
 *
 * scripts/build_recovery.py starts the disposable host and the models. With
 * `--real` the same cases run on real local models, except the ones that stop
 * the service.
 */
import { expect, test, type Browser, type Locator, type Page } from "@playwright/test";
import { randomBytes } from "node:crypto";
import { mkdtempSync, readFileSync, rmSync, symlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { modelName } from "../src/lib/modelPresentation";
import { chooseModelForTurn, keepModelAvailable, signInAsOwner } from "./hosted-provider";

const BASE = process.env.RAIKER_RECOVERY_BASE ?? "";
const REPO = process.env.RAIKER_RECOVERY_REPO ?? "";
const CONTROL = process.env.RAIKER_RECOVERY_CONTROL ?? "";
const [TEXT_ONLY = "", TOOL_CALLER = ""] = (process.env.RAIKER_RECOVERY_MODELS ?? "").split(",");
const OWNER = { user: "RecoveryOwner", password: process.env.RAIKER_RECOVERY_PASSWORD ?? "" };
const SHOTS = process.env.RAIKER_RECOVERY_SHOTS ?? "";
/** A real local model may need to load before it answers. */
const ANSWER = CONTROL ? 30_000 : 240_000;

// One page and one conversation, in order; a failed case starts a new page and the
// rest still run.
test.describe.configure({ mode: "default" });
test.setTimeout(CONTROL ? 120_000 : 600_000);

const PROJECT = "Recovery";
let page: Page;

test.beforeAll(async ({ browser }: { browser: Browser }) => {
  test.setTimeout(120_000);
  if (!BASE) throw new Error("Start this with python scripts/build_recovery.py");
  page = await browser.newPage({ viewport: { width: 1440, height: 1000 }, colorScheme: "light" });
  await signInAsOwner(page, BASE, OWNER);
  await page.goto(`${BASE}/#/models?tab=add&source=local`);
  const row = page.locator(".local-row").filter({ has: page.getByRole("heading", { name: "Ollama", exact: true }) }).first();
  for (const model of [TEXT_ONLY, TOOL_CALLER]) await keepModelAvailable(page, row, model);
  await page.goto(`${BASE}/#/projects`);
  const open = page.getByRole("button", { name: `Open project ${PROJECT}` }).first();
  await expect(open.or(page.getByLabel("New project name")).first()).toBeVisible({ timeout: 30_000 });
  if (!(await open.isVisible())) {
    await page.getByLabel("New project name").fill(PROJECT);
    await page.getByRole("button", { name: "Create project", exact: true }).click();
    await expect(open).toBeVisible({ timeout: 30_000 });
  }
  await page.goto(`${BASE}/#/build`);
  await composer().getByRole("button", { name: "Add to this turn" }).click();
  await page.getByRole("menuitem", { name: "Work in a project" }).click();
  await page.getByLabel("Project for this build").selectOption({ label: PROJECT });
  await expect(page.locator("button.repo-button")).toBeVisible({ timeout: 30_000 });
  if ((await page.locator("button.repo-button").innerText()).includes("demo-repo")) return;
  await page.locator("button.repo-button").click();
  await page.getByLabel("Folder inside this workspace").fill("demo-repo");
  await page.getByRole("button", { name: "Connect repository" }).click();
  await expect(page.locator("button.repo-button")).toContainText("demo-repo", { timeout: 30_000 });
  await page.getByRole("button", { name: "Close repositories" }).click();
});

test.afterAll(async () => { await page?.close(); });

const composer = () => page.getByRole("group", { name: "Build composer" });
const secret = (kind: string) => `${kind}-${randomBytes(4).toString("hex")}`;
const ask = (file: string) => `Read ${file} in the selected repository. Reply with only the value it contains.`;
const turns = () => page.locator(".answer");
const shot = async (name: string) => { if (SHOTS) await page.screenshot({ path: join(SHOTS, `${name}.png`) }); };
const control = async (action: "up" | "down" | "fail" | "work") => { await page.request.post(`${CONTROL}/${action}`); };

async function choose(model: string): Promise<void> {
  await chooseModelForTurn(page, new RegExp(`(${[model, modelName(model)].map((name) => name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|")})`, "i"), "Build composer");
}

async function send(prompt: string): Promise<void> {
  // These are read-only recovery checks. Run requires a verified command
  // sandbox, which the web test job does not install.
  const mode = composer().getByRole("button", { name: /^How much Raiker may do this turn:/ });
  if ((await mode.getAttribute("aria-label")) !== "How much Raiker may do this turn: Plan") {
    await mode.click();
    await page.getByRole("menuitemradio", { name: /^Plan/ }).click();
  }
  await page.locator("#build-prompt").fill(prompt);
  await composer().getByRole("button", { name: "Plan", exact: true }).click();
}

/** Send and return the finished answer. */
async function answer(prompt: string): Promise<Locator> {
  const before = await turns().count();
  await send(prompt);
  await expect(turns()).toHaveCount(before + 1, { timeout: ANSWER });
  await expect(page.locator(".md-live")).toHaveCount(0, { timeout: ANSWER });
  return turns().last();
}

/**
 * The answer is the value and nothing else. A small real model may still add
 * words, which is a fact about the model: the value must be there, and the run
 * records whether the answer was exact.
 */
async function expectOnly(reply: Locator, value: string): Promise<void> {
  const text = (await reply.innerText()).trim();
  if (CONTROL) expect(text).toBe(value);
  else {
    expect(text).toContain(value);
    test.info().annotations.push({ type: "exact answer", description: String(text === value) });
    if (text !== value) console.log(`Not exact: ${JSON.stringify(text)}`);
  }
}

const receipt = () => page.getByTestId("turn-receipt").last();

test("each model shows what it proved, and a stopped service keeps that proof", async () => {
  const evidence = page.getByTestId("model-evidence");
  // The test is in the context panel, beside the model it describes.
  const openContext = async () => {
    const trigger = page.getByRole("button", { name: /^Context for this turn/ });
    if ((await trigger.getAttribute("aria-expanded")) !== "true") await trigger.click();
  };
  const run = async () => {
    await openContext();
    if (!(await evidence.evaluate((node: HTMLDetailsElement) => node.open))) await evidence.locator("summary").click();
    await evidence.getByRole("button", { name: /^Test (this model|again)$/ }).click();
    await expect(evidence.locator("summary")).not.toContainText("Testing…", { timeout: ANSWER });
  };
  await choose(TEXT_ONLY);
  await run();
  await expect(evidence.locator("summary")).toContainText("Direct reads only");
  await expect(evidence).toContainText("Refused by the server");
  await shot("model-evidence-text-only");

  // The composer itself speaks up only for a model that failed part of it.
  await page.keyboard.press("Escape");
  await expect(page.getByTestId("model-evidence-problem")).toContainText("Direct reads only");

  await choose(TOOL_CALLER);
  await expect(page.getByTestId("model-evidence-problem")).toHaveCount(0);
  await openContext();
  await expect(evidence.locator("summary")).toContainText("Not tested");
  await run();
  await expect(evidence.locator("summary")).toContainText("Tools verified");

  if (!CONTROL) return;
  await control("down");
  await run();
  await expect(evidence.locator("summary")).toContainText("Not reachable");
  await expect(evidence).toContainText("The results below are from the last time it did");
  await expect(evidence.getByRole("link", { name: "Check the connection" })).toBeVisible();
  await shot("model-evidence-stopped");
  await control("up");
  await run();
  await expect(evidence.locator("summary")).toContainText("Tools verified");
  await evidence.locator("summary").click();
});

test("a missing file fails visibly, and adding it corrects the same conversation", async () => {
  await choose(TEXT_ONLY);
  const value = secret("release");
  await answer(ask("release.txt"));
  await expect(turns().last()).not.toContainText(value);
  await expect(receipt()).toContainText("1 file read failed");

  writeFileSync(join(REPO, "release.txt"), `${value}\n`);
  await expectOnly(await answer(ask("release.txt")), value);
  await receipt().locator("summary").click();
  await expect(receipt()).toContainText("demo-repo/release.txt");
  await expect(receipt()).toContainText("reading the prompt");

  await choose(TOOL_CALLER);
  await expectOnly(await answer(ask("release.txt")), value);
  const count = await turns().count();
  await shot("recovery-answered");

  // A reload signs the page out of nothing it needs: the conversation returns.
  await page.reload();
  await expect(turns()).toHaveCount(count, { timeout: 30_000 });
  await expectOnly(turns().last(), value);
  await receipt().locator("summary").click();
  await expect(receipt()).toContainText("demo-repo/release.txt");
});

test("the composer names the repository's file, and the read opens that one", async () => {
  const expected = readFileSync(join(REPO, "README.md"), "utf8").trim();
  await choose(TEXT_ONLY);
  await page.locator("#build-prompt").fill(ask("README.md"));
  const target = page.getByTestId("build-file-target");
  await expect(target).toContainText(/Edits go to\s+demo-repo/);
  await expect(target).toContainText("demo-repo/README.md");
  await expect(target).toContainText("Another file has this name");
  await shot("file-target");
  await expectOnly(await answer(ask("README.md")), expected);
  await receipt().locator("summary").click();
  await expect(receipt()).toContainText("demo-repo/README.md");
});

test("a read outside the workspace stays refused, however often it is asked", async () => {
  const outside = secret("outside");
  const folder = mkdtempSync(join(tmpdir(), "raiker-outside-"));
  writeFileSync(join(folder, "private.txt"), `${outside}\n`);
  symlinkSync(join(folder, "private.txt"), join(REPO, "linked.txt"));
  try {
    await choose(TEXT_ONLY);
    for (let attempt = 0; attempt < 2; attempt += 1) {
      await answer(ask("linked.txt"));
      await expect(receipt()).toContainText("1 file read failed");
      await expect(page.locator("main")).not.toContainText(outside);
    }
  } finally {
    rmSync(folder, { recursive: true });
  }
});

test("a model failure is said plainly and the same conversation recovers", async () => {
  test.skip(!CONTROL, "would stop the owner's own model service");
  const value = secret("after");
  writeFileSync(join(REPO, "after.txt"), `${value}\n`);
  await choose(TEXT_ONLY);
  await control("fail");
  await expect(await answer(ask("after.txt"))).toContainText("the provider is returning errors of its own");
  await shot("recovery-model-failed");
  await control("work");
  // Raiker pauses a failing connection for 30 seconds and says so.
  await expect(async () => {
    await expectOnly(await answer(ask("after.txt")), value);
  }).toPass({ intervals: [10_000], timeout: 70_000 });
});

test("an attached file is shown with the turn, and again after a reload", async () => {
  await choose(TEXT_ONLY);
  await composer().getByRole("button", { name: "Add to this turn" }).click();
  await page.getByRole("menuitem", { name: "Upload a file" }).click();
  await page.getByLabel("Upload document").setInputFiles({
    name: "notes.txt", mimeType: "text/plain", buffer: Buffer.from("An attached note.\n"),
  });
  await expect(page.getByLabel("Attached to this prompt").getByRole("button", { name: /^Remove attachment/ })).toHaveCount(1);
  await answer("Say hello.");
  const sent = page.locator(".turn-attachments").last();
  await expect(sent.getByText("notes.txt")).toBeVisible();
  await page.reload();
  await expect(sent.getByText("notes.txt")).toBeVisible({ timeout: 30_000 });
  await sent.scrollIntoViewIfNeeded();
  await shot("recovery-attachment");
});
