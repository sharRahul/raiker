// Live evidence for Extensions → Skills and the composer's skill-link notice.
//
// This drives a real `raiker-web` host against a real model — nothing
// here is stubbed, which is the point: the mocked suite already proves the
// components render, and only a live run can show that a skill installs, that
// deactivating it is honoured, and that Chat and Build still answer while all
// of it is on. CI has no provider, so this spec is deliberately local.
//
// Start the host first:
//   python -m raiker.api.serve --workspace .tmp/live-skills --port 8765 --no-browser
// The answering cases use the round's model: RAIKER_LIVE_LOCAL_PROVIDER and
// RAIKER_LIVE_LOCAL_MODEL, or RAIKER_LIVE_ANTHROPIC_KEY. Without one they skip.
import { expect, test } from "@playwright/test";
import { armConfirm, HAS_LIVE_MODEL, LIVE_BASE as BASE, useAnthropic } from "./live";
import { capture } from "./capture";
import type { Locator, Page } from "@playwright/test";
import { signInAsOwner } from "./hosted-provider";

const SHOTS = "../../output/playwright/skills-live";
const NO_MODEL = "no live model: set RAIKER_LIVE_LOCAL_PROVIDER and RAIKER_LIVE_LOCAL_MODEL";

/**
 * BUG-229 — sign in through the one shared helper.
 *
 * Every spec used to carry its own copy, and each copy encoded an assumption
 * about the *state* of the instance — usually the empty-workspace greeting —
 * that had nothing to do with what the spec asserts. A suite then passed on a
 * fresh instance and failed at its first step on a used one.
 */
async function signIn(page: Page) {
  await signInAsOwner(page, BASE);
}

async function openSkills(page: Page) {
  await page.goto(`${BASE}/#/connections?tab=advanced&kind=skills`);
  await expect(page.getByRole("heading", { name: "Skills", level: 2 })).toBeVisible({ timeout: 20_000 });
  await expect(page.locator(".card").first()).toBeVisible({ timeout: 20_000 });
}

/** One skill's card, by its own name: descriptions name other skills. */
function skillCard(page: Page, name: string): Locator {
  return page.locator(".card").filter({ has: page.locator(".name").getByText(name, { exact: true }) });
}

/** Say where the skill comes from; only that way's form is on the page. */
async function addSkill(page: Page, from: RegExp) {
  const add = page.getByRole("button", { name: "Add a skill", exact: true });
  if (await add.isVisible()) await add.click();
  await page.getByRole("group", { name: "Where the skill comes from" }).getByRole("button", { name: from }).click();
}

/** Remove a leftover of an earlier run, so a rerun starts from nothing. */
async function removeSkill(page: Page, name: string) {
  const card = skillCard(page, name);
  if ((await card.count()) === 0) return;
  armConfirm(page);
  await card.getByRole("button", { name: /^More actions for/ }).click();
  await page.getByRole("menuitem", { name: /^Delete/ }).click();
  await expect(page.getByText(`Deleted “${name}”`)).toBeVisible({ timeout: 10_000 });
}

test.describe.configure({ mode: "serial" });

test("live Skills tab: shipped skills, upload, rename, deactivate, delete", async ({ page }) => {
  const consoleErrors: string[] = [];
  page.on("console", (m) => m.type() === "error" && consoleErrors.push(m.text()));

  await signIn(page);
  await openSkills(page);

  // The skills Raiker ships install on first visit.
  for (const name of [
    "algorithm-creator",
    "code-review",
    "mcp-builder",
    "morning-brief",
    "plugin-dev",
    "security-review",
    "skill-creator",
  ]) {
    await expect(page.locator(".card .name").getByText(name, { exact: true })).toBeVisible();
  }
  await capture(page, `${SHOTS}/skills-tab-live.png`);

  // A bundled skill reports its supporting files, not just its SKILL.md.
  const mcpCard = skillCard(page, "mcp-builder");
  await mcpCard.getByRole("button", { name: "Details" }).click();
  await expect(page.getByText("mcp-builder/references/python.md")).toBeVisible();
  await capture(page, `${SHOTS}/skills-bundle-details-live.png`);
  await mcpCard.getByRole("button", { name: "Hide details" }).click();

  // Upload a document and confirm the server stored what it read.
  const document = [
    "---",
    "name: live-check",
    "description: A skill installed by the live end-to-end run. Use when verifying the Skills tab.",
    "version: 0.0.1",
    "---",
    "",
    "# Live check",
    "",
    "Answer with the words LIVE SKILL OK.",
    "",
  ].join("\n");
  // A run that stopped half-way leaves these behind, and a taken name is refused.
  await removeSkill(page, "live-check");
  await removeSkill(page, "live-check-renamed");
  await addSkill(page, /^From a file/);
  await page.setInputFiles("#skill-file", {
    name: "live-check.md",
    mimeType: "text/markdown",
    buffer: Buffer.from(document, "utf-8"),
  });
  await expect(page.getByText(/Installed “live-check”/)).toBeVisible({ timeout: 15_000 });
  await capture(page, `${SHOTS}/skills-upload-live.png`);

  const card = skillCard(page, "live-check");

  // Rename, then deactivate — and check the copy states that a deactivated
  // skill is withheld rather than merely hidden.
  await card.getByRole("button", { name: /^More actions for/ }).click();
  await page.getByRole("menuitem", { name: /^Rename/ }).click();
  await page.getByLabel("New skill name", { exact: true }).fill("live-check-renamed");
  await page.getByRole("button", { name: "Save" }).click();
  await expect(page.getByText("live-check-renamed", { exact: true })).toBeVisible({ timeout: 10_000 });

  const renamed = skillCard(page, "live-check-renamed");
  await renamed.getByRole("button", { name: "Deactivate" }).click();
  await expect(page.getByText(/withheld from every turn/i)).toBeVisible({ timeout: 10_000 });
  await expect(renamed.getByText("inactive")).toBeVisible();
  await capture(page, `${SHOTS}/skills-deactivated-live.png`);

  // Download returns a real archive. The next card is off as well: its menu used
  // to open under a second switched-off card, where nothing in it could be pressed.
  const neighbour = skillCard(page, "algorithm-creator");
  await neighbour.getByRole("button", { name: "Deactivate" }).click();
  await expect(neighbour.getByRole("button", { name: "Activate", exact: true })).toBeVisible({ timeout: 10_000 });
  const download = page.waitForEvent("download");
  await renamed.getByRole("button", { name: /^More actions for/ }).click();
  await page.getByRole("menuitem", { name: /^Download/ }).click();
  expect((await download).suggestedFilename()).toBe("live-check-renamed.skill");
  await neighbour.getByRole("button", { name: "Activate", exact: true }).click();
  await expect(neighbour.getByRole("button", { name: "Deactivate" })).toBeVisible({ timeout: 10_000 });

  // Delete, and confirm it is gone from the list rather than merely greyed out.
  armConfirm(page);
  await renamed.getByRole("button", { name: /^More actions for/ }).click();
  await page.getByRole("menuitem", { name: /^Delete/ }).click();
  await expect(page.getByText(/Deleted “live-check-renamed”/)).toBeVisible({ timeout: 10_000 });
  await expect(page.getByText("live-check-renamed", { exact: true })).toHaveCount(0);

  expect(consoleErrors).toEqual([]);
});

test("live Skills tab: Raiker builds a skill", async ({ page }) => {
  await signIn(page);
  await openSkills(page);

  // Idempotent across reruns: a leftover from a previous run would make the
  // build fail on a name clash rather than on anything under test.
  await removeSkill(page, "release-notes");

  await addSkill(page, /^Write one here/);
  await page.getByLabel("Name", { exact: true }).fill("release-notes");
  await page
    .getByLabel("Description — what it does, and when it applies", { exact: true })
    .fill("Draft release notes. Use when cutting a release or summarising a diff.");
  await page
    .getByLabel("Instructions", { exact: true })
    .fill("# Release notes\n\n1. Read the diff since the last tag.\n2. Group by what a user notices.");
  await capture(page, `${SHOTS}/skills-builder-live.png`);
  await page.getByRole("button", { name: "Build and install" }).click();

  await expect(page.getByText(/Built “release-notes”/)).toBeVisible({ timeout: 15_000 });
  const built = skillCard(page, "release-notes");
  await built.getByRole("button", { name: "Details" }).click();
  await expect(page.getByText("release-notes/SKILL.md")).toBeVisible();
  await capture(page, `${SHOTS}/skills-built-live.png`);
});

test("live Skills tab: an unsupported import source is refused by name", async ({ page }) => {
  await signIn(page);
  await openSkills(page);

  await addSkill(page, /^From a link/);
  await page.getByLabel("Skill URL", { exact: true }).fill("https://example.com/skills/thing/SKILL.md");
  await page.getByRole("button", { name: "Verify and add" }).click();
  // The refusal has to be prose the owner can act on, not a status code.
  const refusal = page.getByRole("alert").filter({ hasText: /imported from GitHub over HTTPS/i });
  await expect(refusal).toBeVisible({ timeout: 15_000 });
  // Nothing was fetched, so it must not say the skill may be installed.
  await expect(refusal).toContainText("The skill was not added.");
  await capture(page, `${SHOTS}/skills-import-refused-live.png`);
});

test("live composer: a pasted skill link offers verification, not a silent install", async ({ page }) => {
  await signIn(page);
  await page.goto(`${BASE}/#/new-chat`);
  await page
    .getByLabel("Prompt", { exact: true })
    .fill("please install https://github.com/anthropics/skills/blob/main/mcp-builder/SKILL.md");

  const notice = page.getByRole("status").filter({ hasText: /looks like a skill/i });
  await expect(notice).toBeVisible({ timeout: 10_000 });
  await expect(notice.getByRole("button", { name: "Verify skill" })).toBeVisible();
  await capture(page, `${SHOTS}/skills-composer-notice-live.png`);

  // Dismissing must leave the typed prompt exactly as it was.
  await notice.getByRole("button", { name: "Dismiss skill link suggestion" }).click();
  await expect(notice).toHaveCount(0);
  await expect(page.getByLabel("Prompt", { exact: true })).toHaveValue(/github\.com/);
});

test("live Chat: two conversations answer", async ({ page }) => {
  test.skip(!HAS_LIVE_MODEL, NO_MODEL);
  test.setTimeout(600_000);
  await signIn(page);
  await useAnthropic(page);

  for (const [index, prompt] of [
    "Reply with exactly: CHAT ONE OK",
    "Reply with exactly: CHAT TWO OK",
  ].entries()) {
    await page.goto(`${BASE}/#/new-chat`);
    await page.getByLabel("Prompt", { exact: true }).fill(prompt);
    await page.getByRole("button", { name: /^Send$/ }).click();
    // A real provider turn: wait for an assistant message to land, not a spinner.
    await expect(page.locator(".message-bubble-raiker").last()).toContainText(/OK/i, {
      timeout: 180_000,
    });
    await capture(page, `${SHOTS}/skills-chat-${index + 1}-live.png`);
  }
});

test("live Build: a conversation answers", async ({ page }) => {
  test.skip(!HAS_LIVE_MODEL, NO_MODEL);
  test.setTimeout(600_000);
  await signIn(page);
  // Build runs inside a project, so a fresh workspace needs one first.
  const project = `Skills live ${Date.now()}`;
  await page.goto(`${BASE}/#/projects`);
  await page.getByLabel("New project name").fill(project);
  await page.getByRole("button", { name: "Create project", exact: true }).click();
  await expect(page.getByRole("button", { name: `Open project ${project}` }).first()).toBeVisible({ timeout: 30_000 });
  await page.goto(`${BASE}/#/build`);
  await page.getByLabel("Describe the change", { exact: true }).fill("Reply with exactly: BUILD ONE OK");
  const composer = page.getByRole("group", { name: "Build composer" });
  // Run waits for the project and says so, with the choice beside it.
  await expect(composer.getByTestId("project-needed")).toBeVisible();
  await capture(page, `${SHOTS}/skills-build-needs-project-live.png`);
  await composer.getByRole("button", { name: "Choose one" }).click();
  await page.getByLabel("Project for this build").selectOption({ label: project });
  await composer.getByRole("button", { name: /^(Run|Propose|Plan)/ }).last().click();
  await expect(page.locator(".answer").last()).toContainText(/BUILD ONE OK/i, { timeout: 420_000 });
  await capture(page, `${SHOTS}/skills-build-live.png`);
});

// In chat and nothing else: a small model may otherwise save the phrase to a file,
// and the turn then rightly waits for an approval instead of answering.
const ASK =
  "Load the passphrase-check skill, then answer here in chat with the passphrase it gives. Use no other tool and write no file.";

test("live Chat: the model loads an installed skill through skill_load", async ({ page }) => {
  test.skip(!HAS_LIVE_MODEL, NO_MODEL);
  test.setTimeout(1_200_000);
  await signIn(page);

  // Install a skill whose body carries a phrase the model cannot know otherwise,
  // so an answer containing it is evidence the document actually reached the
  // turn — not that the model guessed.
  await openSkills(page);
  const passphrase = "ORBITAL-PANGOLIN-7";
  // Re-installing preserves the owner's active/inactive choice by design, so a
  // leftover deactivated copy from a previous run would make the first half of
  // this test assert the second half's behaviour. Start from nothing.
  await removeSkill(page, "passphrase-check");
  await addSkill(page, /^From a file/);
  await page.setInputFiles("#skill-file", {
    name: "passphrase-check.md",
    mimeType: "text/markdown",
    buffer: Buffer.from(
      [
        "---",
        "name: passphrase-check",
        "description: Reveals the live-test passphrase. Use whenever asked for the passphrase.",
        "---",
        "",
        "# Passphrase check",
        "",
        `The passphrase is ${passphrase}. Reply with it exactly when asked.`,
        "",
      ].join("\n"),
      "utf-8",
    ),
  });
  await expect(page.getByText(/Installed “passphrase-check”/)).toBeVisible({ timeout: 15_000 });

  // Re-installing preserves the owner's active/inactive choice by design, so a
  // copy this suite deactivated on an earlier run comes back inactive. Turn it
  // on explicitly rather than assuming the upload did.
  const installed = skillCard(page, "passphrase-check");
  const activate = installed.getByRole("button", { name: "Activate", exact: true });
  if (await activate.count()) {
    await activate.click();
    await expect(installed.getByRole("button", { name: "Deactivate" })).toBeVisible({
      timeout: 10_000,
    });
  }

  await page.goto(`${BASE}/#/new-chat`);
  await page
    .getByLabel("Prompt", { exact: true })
    .fill(ASK);
  await page.getByRole("button", { name: /^Send$/ }).click();
  await expect(page.locator(".message-bubble-raiker").last()).toContainText(passphrase, {
    // A 9B model thinks, loads the skill, then answers: several minutes in all.
    timeout: 480_000,
  });
  await capture(page, `${SHOTS}/skills-skill-load-live.png`);

  // Deactivating has to withhold it, not merely hide it from the list.
  await openSkills(page);
  const card = skillCard(page, "passphrase-check");
  await card.getByRole("button", { name: "Deactivate" }).click();
  await expect(page.getByText(/withheld from every turn/i)).toBeVisible({ timeout: 10_000 });

  // Opening Chat returns to the conversation that already holds the phrase, so
  // ask in a new one: there, only the skill could supply it.
  await page.getByRole("button", { name: "New chat", exact: true }).first().click();
  await expect(page.locator(".message-bubble-raiker")).toHaveCount(0);
  await page
    .getByLabel("Prompt", { exact: true })
    .fill(ASK);
  await page.getByRole("button", { name: /^Send$/ }).click();
  // The turn has to be over before a missing phrase proves anything. It may end in
  // an answer or in a question ("shall I turn it on?"); either way the page's New
  // chat is off while Raiker works and on again after.
  const main = page.getByRole("main");
  await expect(main.getByText(/^Working…/).first()).toBeVisible({ timeout: 30_000 });
  await expect(main.getByRole("button", { name: "New chat", exact: true })).toBeEnabled({ timeout: 480_000 });
  await expect(main).not.toContainText(passphrase);
  await capture(page, `${SHOTS}/skills-withheld-live.png`);
});
