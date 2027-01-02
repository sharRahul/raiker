import { expect, test, type Page } from "@playwright/test";
import { signInAsOwner } from "./hosted-provider";
import { LIVE_BASE as BASE } from "./live";

async function setImagePermission(page: Page, enabled: boolean) {
  await page.evaluate(async (enable) => {
    const csrf = document.cookie.match(/(?:^|; )raiker_csrf=([^;]+)/)?.[1];
    const headers = { "Content-Type": "application/json", "X-Raiker-CSRF": csrf ?? "" };
    const path = "/api/capability-gates/image_generation";
    async function post(operation: string, body: Record<string, string>) {
      const response = await fetch(`${path}/${operation}`, { method: "POST", headers, body: JSON.stringify(body) });
      if (!response.ok) throw new Error(`Image permission ${operation}: ${await response.text()}`);
    }
    if (enable) {
      await post("threat-ack", { reason: "Disposable local image test" });
      await post("set", { target_state: "enabled_runtime", confirmation_token: "confirm" });
    } else {
      const hosted = await fetch("/api/capability-gates/hosted_model_runtime/set", {
        method: "POST", headers, body: JSON.stringify({ target_state: "disabled" }),
      });
      if (!hosted.ok) throw new Error(`Hosted model permission: ${await hosted.text()}`);
      await post("set", { target_state: "disabled" });
    }
  }, enabled);
}

test("Design generates a local image and reopens the stored PNG after reload", async ({ page }, testInfo) => {
  test.skip(process.env.RAIKER_LIVE_LOCAL_IMAGE !== "1", "Needs a disposable Mac host with the local diffusion runtime installed.");
  test.setTimeout(420_000);
  await page.route("**/*", async (route) => {
    if (new URL(route.request().url()).origin === new URL(BASE).origin) await route.continue();
    else await route.abort();
  });
  await signInAsOwner(page, BASE);
  await setImagePermission(page, false);
  await page.goto(`${BASE}/#/design`);
  const prompt = "Studio product photograph of a cobalt-blue ceramic mug on a warm gray backdrop";
  const generate = page.getByRole("button", { name: "Generate", exact: true });
  await page.getByRole("textbox", { name: "Describe the image" }).fill(prompt);
  await expect(generate).toBeDisabled();

  await setImagePermission(page, true);
  await page.reload();
  await page.getByRole("textbox", { name: "Describe the image" }).fill(prompt);
  await expect(page.getByRole("button", { name: "Model for this turn: Z Image Turbo" })).toBeVisible();
  const responsePromise = page.waitForResponse(
    (response) => new URL(response.url()).pathname === "/api/images" && response.request().method() === "POST",
    { timeout: 335_000 },
  );
  await generate.click();
  const response = await responsePromise;
  expect(response.ok(), response.ok() ? undefined : await response.text()).toBe(true);
  const generated = await response.json();
  expect(generated).toMatchObject({ provider: "stable-diffusion.cpp", model: "Z-Image-Turbo", size: "1024x1024" });
  await expect(page.getByRole("region", { name: "Canvas", exact: true }).getByRole("img", { name: prompt })).toBeVisible();

  await page.reload();
  await page.getByRole("button", { name: `Open ${prompt} on the canvas`, exact: true }).click();
  const image = page.getByRole("region", { name: "Canvas", exact: true }).getByRole("img", { name: prompt });
  await expect(image).toBeVisible();
  await expect.poll(() => image.evaluate((node) => (node as HTMLImageElement).naturalWidth)).toBe(1024);
  await expect(image).toHaveAttribute("src", `/api/images/${generated.generation_id}/bytes`);
  await page.screenshot({ path: testInfo.outputPath("reopened-local-image.png") });
});
