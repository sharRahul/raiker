/**
 * A local MCP server starts in the sandbox when the only Python is one a
 * toolchain manager (uv, pyenv) installed in the home folder. Needs a host
 * whose sandbox is enforced and whose `python` is such an install or a
 * virtualenv made from one.
 */
import { mkdirSync } from "node:fs";
import { expect, test } from "@playwright/test";
import { settled } from "./destinations";
import { enableCapability, signInAsOwner } from "./hosted-provider";
import { LIVE_BASE } from "./live";

const SHOTS = "../output/playwright/mcp-managed-python";

test("RT-MCPPY-01 a generated local server connects and lists its tools", async ({ page }) => {
  test.setTimeout(180_000);
  mkdirSync(SHOTS, { recursive: true });
  await signInAsOwner(page, LIVE_BASE);
  await enableCapability(page, LIVE_BASE, "MCP builder", "Live check: managed Python");
  await enableCapability(page, LIVE_BASE, "MCP connector", "Live check: managed Python");
  await page.goto(`${LIVE_BASE}/#/connections?tab=advanced&kind=mcp`);
  await settled(page);
  await page.getByText("Developer example — generate a local sample server").click();
  await page.getByLabel("Server name").fill("managedpython");
  await page.getByRole("button", { name: "Generate example server" }).click();
  const card = page.locator("li.card").filter({ hasText: "managedpython" });
  await expect(card).toBeVisible({ timeout: 30_000 });
  await card.getByRole("button", { name: "Test" }).click();
  await expect(page.getByText(/managedpython: connected · 2 tool/)).toBeVisible({ timeout: 60_000 });
  await card.scrollIntoViewIfNeeded();
  await page.screenshot({ path: `${SHOTS}/01-connected.png` });
});
