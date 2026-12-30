// @vitest-environment node
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

/** One badge style: `.badge` and its tones live in app.css and nowhere else. */
const LIB = join(process.cwd(), "src/lib");
const files = readdirSync(LIB, { recursive: true, encoding: "utf8" }).filter((name) => name.endsWith(".svelte"));
const PAINT = /(?:^|;)\s*(?:background|border|border-color|border-radius|color|padding|font-size|font-weight)\s*:/;

describe("badges", () => {
  it("are painted by the shared rule, so a component only places them", () => {
    const own: string[] = [];
    for (const name of files) {
      const source = readFileSync(join(LIB, name), "utf8");
      const style = source.slice(source.lastIndexOf("<style")).replace(/\/\*[\s\S]*?\*\//g, "");
      for (const [, selector, body] of style.matchAll(/([^{}]+)\{([^{}]*)\}/g)) {
        if (/\.badge(?![\w-])/.test(selector) && PAINT.test(body)) own.push(`${name}: ${selector.trim()}`);
      }
    }
    expect(own).toEqual([]);
  });

  it("never sit on something that is pressed as a filter or a choice", () => {
    const pressed = files.filter((name) =>
      /<button[^>]*class="[^"]*(?<![\w-])badge(?![\w-])/.test(readFileSync(join(LIB, name), "utf8")));
    expect(pressed).toEqual([]);
  });
});
