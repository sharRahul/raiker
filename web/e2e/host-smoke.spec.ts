import { expect, test } from "@playwright/test";
import { signInAsOwner } from "./hosted-provider";

test("the local host supports owner sign-in, durable notes, and browser reconnect", async ({ page, context }) => {
  test.setTimeout(100_000);
  const base = process.env.RAIKER_SMOKE_BASE;
  const password = process.env.RAIKER_SMOKE_PASSWORD;
  if (!base || !password) throw new Error("Launch the smoke host with python scripts/live_browser_smoke.py");

  const credentials = { user: "SmokeOwner", password };
  await signInAsOwner(page, base, credentials);
  await page.goto(`${base}/#/notes`);
  await page.getByRole("button", { name: "New note", exact: true }).click();
  const name = page.getByRole("textbox", { name: "New note name" });
  await name.fill("Smoke note");
  await name.press("Enter");
  const text = "A saved note survives a browser disconnect.";
  const editor = page.getByRole("textbox", { name: "Note text" });
  if (!(await editor.isVisible())) {
    const edit = page.getByRole("button", { name: "Edit", exact: true });
    await expect(editor.or(edit).first()).toBeVisible();
    if (!(await editor.isVisible())) await edit.click();
  }
  await editor.fill(text);
  await page.getByRole("button", { name: "Save note", exact: true }).click();
  await expect(page.getByRole("status").filter({ hasText: "Saved" })).toBeVisible();

  await context.setOffline(true);
  expect(await page.evaluate(async () => {
    try { await fetch("/api/health", { cache: "no-store" }); return true; }
    catch { return false; }
  })).toBe(false);
  await context.setOffline(false);
  const health = await page.request.get(`${base}/api/health`);
  expect(health.ok()).toBe(true);
  const feed = page.waitForResponse((response) => new URL(response.url()).pathname === "/api/live/changes");
  await page.goto(`${base}/#/tasks`);
  expect((await feed).headers()["content-type"]).toContain("text/event-stream");

  // A fresh context cannot restore the browser's draft or previous login.
  const browser = context.browser();
  if (!browser) throw new Error("Expected a browser for the second sign-in");
  const fresh = await browser.newContext();
  try {
    const reader = await fresh.newPage();
    await signInAsOwner(reader, base, credentials);
    await reader.goto(`${base}/#/notes?note=Smoke%20note.md`);
    const persisted = reader.getByText(text, { exact: true });
    const persistedEditor = reader.getByRole("textbox", { name: "Note text" });
    await expect(persisted.or(persistedEditor).first()).toBeVisible();
    if (await persistedEditor.isVisible()) await expect(persistedEditor).toHaveValue(text);
    else await expect(persisted).toBeVisible();
  } finally {
    await fresh.close();
  }
});
