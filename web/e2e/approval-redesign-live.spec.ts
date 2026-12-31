/** Real owner controls and a local-model proposal; no consequential effect accepted. */
import { join } from "node:path";
import { expect, test } from "@playwright/test";
import { capture } from "./capture";
import { chooseModelForTurn, signInAsOwner } from "./hosted-provider";
import { LIVE_BASE as BASE } from "./live";

test("shared approval actions stay reviewable at desktop and laptop widths", async ({ page }) => {
  test.setTimeout(600_000);
  page.setDefaultTimeout(60_000);
  await signInAsOwner(page, BASE);
  await page.goto(`${BASE}/#/capabilities?category=advanced`);
  await page.getByRole("button", { name: /Approval mode:/ }).click();
  await page.getByRole("menuitemradio", { name: /Ask first/ }).click();
  await expect(page.getByRole("button", { name: /Approval mode: Ask first/ })).toBeVisible();
  await page.goto(`${BASE}/#/new-chat`);
  await chooseModelForTurn(page, /9B/i, "Message composer");
  await page.getByPlaceholder("What would you like Raiker to do?").fill(
    "Use write_file once to prepare approval-demo.txt containing exactly 'Synthetic approval review'. " +
    "Do not run commands or do anything else. Let the runtime ask for its decision.",
  );
  await page.getByRole("button", { name: "Send", exact: true }).click();
  await expect(page.getByRole("button", { name: /^Yes, (just this once|with the parts I kept|save it)/ }).first()).toBeVisible({ timeout: 240_000 });
  for (const width of [1440, 1024]) {
    await page.setViewportSize({ width, height: 1000 });
    await expect(page.getByRole("button", { name: "No", exact: true }).first()).toBeVisible();
    await expect(page.getByRole("button", { name: "No, and tell Raiker what to do instead" }).first()).toBeVisible();
    expect(await page.locator("main").evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true);
    await capture(page, join(import.meta.dirname, "..", "..", "output", "playwright", `approval-redesign-chat-${width}.png`));
  }
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto(`${BASE}/#/approvals`);
  const item = page.getByRole("option", { name: /Write file.*approval-demo/i }).first();
  await expect(item).toBeVisible();
  await item.click();
  // It came up in a conversation, so Approvals sends the owner back there to decide.
  const review = page.getByRole("region", { name: "Selected item" });
  await expect(review.getByText(/Decide it there, beside the work it belongs to/)).toBeVisible();
  await expect(review.getByRole("button", { name: /^(Yes|No)/ })).toHaveCount(0);
  await capture(page, join(import.meta.dirname, "..", "..", "output", "playwright", "approval-redesign-inbox.png"));
  await review.getByRole("link", { name: "Open the conversation" }).last().click();
  // Declined at once, while the reopened conversation is still loading: the turn goes on.
  await page.getByRole("button", { name: "No", exact: true }).click();
  await expect(page.getByRole("main")).toContainText(/not permitted/, { timeout: 90_000 });
  await capture(page, join(import.meta.dirname, "..", "..", "output", "playwright", "approval-redesign-declined.png"));
});
