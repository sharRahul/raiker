/**
 * The places an owner reaches from Discover, Settings, Tasks and Build, on a
 * disposable host started by scripts/build_recovery.py.
 *
 * A starter persona is saved and given to a routine, the same tasks are read as
 * a list and as a board, an accent is previewed, kept and survives a reload, and
 * the owner's own running page opens beside Build without Raiker's cookies.
 */
import { expect, test, type Page } from "@playwright/test";
import { createServer, type Server } from "node:http";
import type { AddressInfo } from "node:net";
import { join } from "node:path";
import { modelName } from "../src/lib/modelPresentation";
import { chooseModelForTurn, keepModelAvailable, signInAsOwner } from "./hosted-provider";

const BASE = process.env.RAIKER_RECOVERY_BASE ?? "";
const OWNER = { user: "RecoveryOwner", password: process.env.RAIKER_RECOVERY_PASSWORD ?? "" };
const SHOTS = process.env.RAIKER_RECOVERY_SHOTS ?? "";

// The offline models answer at once; a real one on this computer may have to load first.
const ANSWER_MS = process.env.RAIKER_RECOVERY_OLLAMA ? 60_000 : 240_000;
test.setTimeout(ANSWER_MS + 30_000);

const MODEL = (process.env.RAIKER_RECOVERY_MODELS ?? "").split(",")[1] ?? "";

/** Keep the tool-calling model and test it, which is what lets work be saved. */
async function readyModel(page: Page): Promise<RegExp> {
  const label = new RegExp([MODEL, modelName(MODEL)].map((name) => name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|"), "i");
  await page.goto(`${BASE}/#/models?tab=add&source=local`);
  const row = page.locator(".local-row").filter({ has: page.getByRole("heading", { name: "Ollama", exact: true }) }).first();
  await keepModelAvailable(page, row, MODEL);
  await page.goto(`${BASE}/#/build`);
  await chooseModelForTurn(page, label, "Build composer");
  // The model's test is in the context panel, beside the model it describes.
  await page.getByRole("button", { name: /^Context for this turn/ }).click();
  const evidence = page.getByTestId("model-evidence");
  await evidence.locator("summary").click();
  await evidence.getByRole("button", { name: "Test this model" }).click();
  await expect(evidence.locator("summary")).toContainText("Tools verified", { timeout: ANSWER_MS });
  return label;
}

const shot = async (page: Page, name: string) => { if (SHOTS) await page.screenshot({ path: join(SHOTS, `${name}.png`) }); };

test.beforeEach(async ({ page }) => {
  if (!BASE) throw new Error("Start this with python scripts/build_recovery.py");
  await signInAsOwner(page, BASE, OWNER);
});

test("a persona found in Discover answers a routine, and the board shows the same tasks", async ({ page }) => {
  const model = await readyModel(page);
  await page.goto(`${BASE}/#/extensions?tab=discover`);
  await expect(page.getByRole("group", { name: "What to discover" })).toBeVisible();
  await expect(page.getByText("Loading connectors…")).toBeHidden({ timeout: 15_000 });
  await shot(page, "tour-discover");
  await page.getByRole("group", { name: "What to discover" }).getByRole("button", { name: "Personas" }).click();
  await page.getByRole("button", { name: /^Use / }).first().click();
  const personas = page.getByTestId("personas");
  const form = page.getByRole("dialog", { name: "Add persona" });
  await form.getByRole("radio").nth(2).check({ force: true });
  await shot(page, "tour-persona");
  await form.getByRole("button", { name: /^Save/ }).click();
  await expect(personas.getByRole("list", { name: "Your personas" }).getByRole("listitem")).toHaveCount(1);

  await page.goto(`${BASE}/#/extensions?tab=discover`);
  await page.getByRole("group", { name: "What to discover" }).getByRole("button", { name: "Routines" }).click();
  await page.getByRole("button", { name: /^Use / }).first().click();
  await expect(page.getByLabel("Answer as")).toBeVisible({ timeout: 15_000 });
  await page.getByLabel("Answer as").selectOption({ index: 1 });
  await chooseModelForTurn(page, model, "Plan work");
  await shot(page, "tour-routine");
  await page.getByRole("button", { name: /^(Schedule|Save routine|Create|Start|Add)/ }).last().click();
  await expect(page.getByText(/^1 open|1 scheduled/).first()).toBeVisible({ timeout: 15_000 });
  await page.getByRole("button", { name: "Board", exact: true }).click();
  await expect(page.getByRole("button", { name: "Board", exact: true })).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByRole("region", { name: /^Planned 1/ }).getByRole("link")).toHaveCount(1);
  await shot(page, "tour-board");
});

test("an accent is previewed, kept on this device, and undone by Discard", async ({ page }) => {
  await page.goto(`${BASE}/#/settings?tab=personalisation`);
  const accents = page.getByRole("radiogroup", { name: "Accent colour" });
  const root = page.locator("html");
  await accents.getByRole("radio", { name: "Violet" }).click();
  await expect(root).toHaveAttribute("data-accent", "violet");
  // Colours ease between accents; the picture is of the settled one.
  await page.waitForTimeout(400);
  await shot(page, "tour-accent");
  await page.getByRole("button", { name: "Discard changes" }).click();
  await expect(root).not.toHaveAttribute("data-accent", /./);
  await accents.getByRole("radio", { name: "Green" }).click();
  await page.getByRole("button", { name: "Save changes" }).click();
  await page.reload();
  await expect(root).toHaveAttribute("data-accent", "green");
});

test.describe("a running page beside Build", () => {
  let server: Server;
  const cookies: (string | undefined)[] = [];
  test.beforeAll(async () => {
    server = createServer((request, response) => {
      cookies.push(request.headers.cookie);
      response.setHeader("content-type", "text/html");
      response.end("<!doctype html><title>Demo</title><h1>My running page</h1>");
    });
    await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  });
  test.afterAll(() => { server.close(); });

  test("opens only when asked and carries none of Raiker's cookies", async ({ page }) => {
    const port = (server.address() as AddressInfo).port;
    await page.goto(`${BASE}/#/build`);
    await page.getByRole("button", { name: "Show background work" }).click();
    await page.getByRole("tab", { name: "Preview" }).click();
    await page.getByRole("button", { name: "Running page" }).click();
    const address = page.getByLabel("Address of your page");
    await address.fill(`http://127.0.0.1:${port}`);
    expect(cookies).toEqual([]);
    await address.press("Enter");
    await expect(page.frameLocator("iframe").getByRole("heading", { name: "My running page" })).toBeVisible();
    expect(cookies.length).toBeGreaterThan(0);
    expect(cookies.every((value) => value === undefined)).toBe(true);
    await shot(page, "tour-page-preview");
    // Raiker's own address is never framed inside itself.
    await address.fill(BASE);
    await address.press("Enter");
    await expect(page.locator("iframe")).toHaveCount(0);
  });
});

test("every badge has the one shared style, readable in light and dark", async ({ page }) => {
  const pages = [
    ["discover", "extensions?tab=discover"], ["channels", "extensions?tab=channels"], ["mcp", "extensions?tab=advanced"], ["models", "models"], ["providers", "models?tab=add"],
    ["memory", "memory"], ["permissions", "capabilities"], ["profiles", "settings?tab=execution"],
    ["security", "settings?tab=security"], ["voice", "settings?tab=voice"], ["work", "work?tab=tasks"],
  ];
  let seen = 0;
  for (const theme of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
    for (const [name, route] of pages) {
      await page.goto(`${BASE}/#/${route}`);
      await page.locator("main").waitFor();
      await page.waitForTimeout(700);
      const badges = await page.locator(".badge").evaluateAll((all) => {
        const rgb = (value: string) => (value.match(/[\d.]+/g) ?? []).map(Number);
        const over = (top: number[], under: number[]) => {
          const a = top[3] ?? 1;
          return [0, 1, 2].map((i) => top[i] * a + under[i] * (1 - a));
        };
        const light = (c: number[]) => {
          const [r, g, b] = c.map((v) => (v / 255 <= 0.03928 ? v / 255 / 12.92 : ((v / 255 + 0.055) / 1.055) ** 2.4));
          return 0.2126 * r + 0.7152 * g + 0.0722 * b;
        };
        return all.filter((el) => el.checkVisibility()).map((el) => {
          const layers: number[][] = [];
          for (let node: Element | null = el; node; node = node.parentElement) layers.unshift(rgb(getComputedStyle(node).backgroundColor));
          const ground = layers.reduce((under, top) => over(top, under), [255, 255, 255]);
          const style = getComputedStyle(el);
          const [hi, lo] = [light(over(rgb(style.color), ground)), light(ground)].sort((a, b) => b - a);
          const count = el.classList.contains("badge-count");
          return { text: el.textContent?.trim() ?? "", count, radius: style.borderTopLeftRadius, size: style.fontSize,
            weight: style.fontWeight, ratio: (hi + 0.05) / (lo + 0.05) };
        });
      });
      seen += badges.length;
      for (const badge of badges) {
        expect(badge.ratio, `${name} ${theme}: "${badge.text}"`).toBeGreaterThanOrEqual(4.5);
        expect(badge.weight).toBe("600");
      }
      const words = badges.filter((badge) => !badge.count);
      expect(new Set(words.map((badge) => `${badge.radius} ${badge.size}`)).size, `${name} ${theme}`).toBeLessThanOrEqual(1);
      await shot(page, `badges-${name}-${theme}`);
    }
  }
  expect(seen).toBeGreaterThanOrEqual(20);
});

test("third parties carry their own marks, in light and dark", async ({ page }) => {
  const server = (id: string, name: string, endpoint: string | null) => ({
    server_id: id, name, command: endpoint ? [] : ["uvx", name], template: null, transport: endpoint ? "http" : "stdio", status: "connected",
    created_at: "2026-12-29T00:00:00Z", last_connected_at: null, tools: [], tool_count: 0, tool_declarations: [], unsupported_features: [],
    endpoint_url: endpoint, auth_ref: null, monitor_state: "active", paused_reason: null, paused_at: null, protocol_version: null, scope: null,
    source: "owner", source_plugin: null, purpose: null, purpose_from: "none", pending_tools: [], vault_env: [], runs_as: "owner", call_mode: "ask",
  });
  await page.route("**/api/mcp/servers", (route) => route.request().method() === "GET"
    ? route.fulfill({ json: [server("m1", "linear", "https://mcp.linear.app/mcp"), server("m2", "github", "https://github.example.net/mcp"), server("m3", "blender", null)] })
    : route.continue());
  /** Every image drawn has loaded, and none came from another site. */
  const marks = (scope: string) => page.locator(`${scope} :is(.provider-logo, .connector-logo)`).evaluateAll((all) =>
    all.map((el) => ({ name: el.getAttribute("aria-label"), img: el.querySelector("img")?.getAttribute("src") ?? null,
      loaded: el.querySelector("img") ? (el.querySelector("img") as HTMLImageElement).naturalWidth > 0 : null })));
  const check = async (name: string, scope: string, expected: string[]) => {
    await expect(page.locator(`${scope} :is(.provider-logo, .connector-logo):visible`).first()).toBeVisible({ timeout: 15_000 });
    await expect.poll(async () => (await marks(scope)).filter((mark) => mark.loaded === false)).toEqual([]);
    const found = await marks(scope);
    for (const label of expected) expect(found.find((mark) => mark.name === `${label} logo`)?.img, `${name}: ${label}`).toMatch(/^\/(provider|connector)-logos\//);
    await shot(page, `icons-${name}`);
    return found;
  };
  for (const theme of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
    await page.goto(`${BASE}/#/models?tab=add&source=account`);
    await check(`account-${theme}`, "[role=dialog]", ["Anthropic", "OpenAI"]);
    await page.goto(`${BASE}/#/models?tab=add&source=local`);
    await check(`local-${theme}`, "[role=dialog]", ["Ollama", "LM Studio"]);
    await page.goto(`${BASE}/#/extensions?tab=channels`);
    await page.getByRole("button", { name: "Add channel" }).click();
    await check(`channels-${theme}`, "[role=dialog]", ["Telegram", "Slack", "Discord", "Signal"]);
    await page.goto(`${BASE}/#/extensions?tab=advanced`);
    const servers = await check(`mcp-${theme}`, "main", ["linear"]);
    expect(servers.find((mark) => mark.name === "github logo")?.img, "a name alone does not earn a company's mark").toBeNull();
  }
});
