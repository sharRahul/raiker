import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

/**
 * Three weights: 400 for text, 500 for labels and controls, 600 for titles and
 * the main action. When nearly everything was 600 to 850, nothing stood out.
 */
const ROOT = join(process.cwd(), "src");
const files = readdirSync(ROOT, { recursive: true, encoding: "utf8" }).filter((name) => /\.(svelte|css)$/.test(name));
// An answer's own bold and its code colouring belong to the model's text.
const ANSWER = /Markdown\.svelte$/;

function rules(name: string): { selector: string; weight: string }[] {
  const source = readFileSync(join(ROOT, name), "utf8");
  const from = name.endsWith(".svelte") ? source.lastIndexOf("<style") : 0;
  if (from < 0) return [];
  const style = source.slice(from).replace(/\/\*[\s\S]*?\*\//g, "");
  return [...style.matchAll(/([^{};]+)\{([^{}]*)\}/g)].flatMap(([, selector, body]) =>
    [...body!.matchAll(/font-weight:\s*([^;}]+)/g)].map((match) => ({ selector: selector!.trim(), weight: match[1]!.trim() })),
  );
}

describe("text weight", () => {
  it("uses 400, 500 and 600 only, outside an answer", () => {
    const heavy = files
      .filter((name) => !ANSWER.test(name))
      .flatMap((name) => rules(name).filter((rule) => rule.selector !== "@font-face").map((rule) => ({ name, ...rule })))
      .filter((rule) => !["400", "500", "600", "inherit"].includes(rule.weight))
      .map((rule) => `${rule.name}: ${rule.selector} = ${rule.weight}`);
    expect(heavy).toEqual([]);
  });

  it("sets strong itself, so it cannot turn black inside a heavier line", () => {
    const strong = rules("app.css").find((rule) => /^strong,/.test(rule.selector));
    expect(strong?.weight).toBe("500");
  });
});

describe("text size", () => {
  it("uses one reading size for the page, Chat and Build", () => {
    const read = (name: string) => readFileSync(join(ROOT, name), "utf8");
    expect(read("app.css")).toMatch(/\nbody \{[^}]*font-size: var\(--text-md\);/);
    for (const view of ["ChatView", "BuildView"]) {
      expect(read(`lib/views/${view}.svelte`), view).toContain("font-size: calc(var(--text-md) * var(--chat-text-scale, 1));");
    }
  });
});

describe("dropdowns", () => {
  it("take their box from app.css, so every page draws the same one", () => {
    const own: string[] = [];
    for (const file of (readdirSync(ROOT, { recursive: true }) as string[]).filter((name) => name.endsWith(".svelte"))) {
      const source = readFileSync(join(ROOT, file), "utf8");
      const style = source.slice(source.lastIndexOf("<style")).replace(/\/\*[\s\S]*?\*\//g, "");
      if (!source.includes("<style")) continue;
      for (const [, selector, body] of style.matchAll(/([^{};]+)\{([^{}]*)\}/g)) {
        if (!/(?<![\w.-])select(?![\w-])/.test(selector ?? "")) continue;
        if (/(?:^|[;\s])(?:border(?:-radius)?|padding|(?:min-)?height|background(?:-color)?|font-size)\s*:/.test(body ?? "")) {
          own.push(`${file.split("/").pop()}: ${(selector ?? "").trim()}`);
        }
      }
    }
    expect(own).toEqual([]);
  });
});
