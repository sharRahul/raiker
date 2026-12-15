import { expect, test } from "@playwright/test";
import { hubReachability } from "./destinations";

test("a Hub failure does not hide unrelated server errors", async ({ page }) => {
  const origin = "http://127.0.0.1:8765";
  const hubPath = "/api/hugging-face/models";
  const tasksPath = "/api/tasks";
  await page.route(origin + "/", (route) => route.fulfill({ contentType: "text/html", body: "<title>Sweep</title>" }));
  await page.route(origin + hubPath, (route) => route.fulfill({ status: 503 }));
  await page.route(origin + tasksPath, (route) => route.fulfill({ status: 500 }));
  const hub = hubReachability(page);
  const errors: { text: string; url: string }[] = [];
  page.on("console", (message) => {
    if (message.type() === "error") errors.push({ text: message.text(), url: message.location().url });
  });

  await page.goto(origin);
  await page.evaluate(async (paths) => {
    for (const path of paths) await fetch(path);
  }, [hubPath, tasksPath]);

  await expect.poll(() => errors.filter(({ url }) => url === origin + tasksPath)).toHaveLength(1);
  expect(hub.refused()).toBe(true);
  expect(errors.some(({ url }) => url === origin + hubPath)).toBe(true);
  expect(hub.filter(errors)).toEqual([expect.stringContaining("500")]);
});
