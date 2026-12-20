/**
 * RT-LEASE-01 — two windows on one conversation, on a running host.
 *
 * The send lease (`conversationLease.svelte.ts`) lets one window send to a
 * conversation; the others read along with **Send from here**. Its unit tests
 * fake the channel; this case runs two real windows of one browser, sharing
 * the origin's BroadcastChannel as two desktop windows do.
 *
 * Needs a running `raiker-web` with at least one conversation. No turn is sent.
 */
import { expect, test } from "@playwright/test";

import { signInAsOwner } from "./hosted-provider";
import { LIVE_BASE as BASE } from "./live";

const READS_ALONG = "This conversation is open in another window, which is where it sends from.";

test("RT-LEASE-01 — one of two windows sends; closing it hands Send to the other", async ({ context, page }) => {
  test.setTimeout(180_000);
  await signInAsOwner(page, BASE);
  const sessions = await (await page.request.get(`${BASE}/api/sessions`)).json();
  const list = Array.isArray(sessions) ? sessions : (sessions.sessions ?? []);
  const sessionId: string | undefined = list[0]?.session_id ?? list[0]?.id;
  test.skip(!sessionId, "the host has no conversation to open");
  const url = `${BASE}/#/chat?session=${encodeURIComponent(sessionId as string)}`;

  await page.goto(url);
  const composer = page.getByLabel(/^(Message|Ask|Describe)/).first();
  await expect(composer).toBeVisible({ timeout: 60_000 });
  await expect(page.getByText(READS_ALONG)).toHaveCount(0);

  const second = await context.newPage();
  await second.goto(url);
  await expect(second.getByText(READS_ALONG)).toBeVisible({ timeout: 30_000 });
  await expect(second.getByRole("button", { name: "Send from here" })).toBeVisible();
  // The first window keeps sending.
  await expect(page.getByText(READS_ALONG)).toHaveCount(0);

  // Send from here moves the lease; the first window then reads along.
  await second.getByRole("button", { name: "Send from here" }).click();
  await expect(second.getByText(READS_ALONG)).toHaveCount(0, { timeout: 10_000 });
  await expect(page.getByText(READS_ALONG)).toBeVisible({ timeout: 10_000 });

  // Closing the holder hands Send back without any click.
  await second.close();
  await expect(page.getByText(READS_ALONG)).toHaveCount(0, { timeout: 15_000 });
});
