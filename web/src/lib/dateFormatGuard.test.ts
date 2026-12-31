import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

const LIB = join(process.cwd(), "src/lib");
/**
 * General shows the owner's format as they choose it, before it is saved, so it
 * passes the locale itself; format.ts is where the rule lives.
 */
const ALLOWED = new Set(["format.ts", "views/settings/General.svelte"]);

describe("dates follow Settings › Dates and times", () => {
  it("formats no date outside format.ts", () => {
    const offenders = (readdirSync(LIB, { recursive: true }) as string[])
      .map((file) => file.replaceAll("\\", "/"))
      .filter((file) => /\.(svelte|ts)$/.test(file) && !file.endsWith(".test.ts") && !ALLOWED.has(file))
      .filter((file) =>
        /toLocale(Date|Time)String\(|new Date\([^;{}]*?\)\.toLocaleString\(/.test(readFileSync(join(LIB, file), "utf8")),
      );
    expect(offenders).toEqual([]);
  });
});
