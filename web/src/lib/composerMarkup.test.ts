import { describe, expect, it } from "vitest";
import { atomicTokenBefore, caretAcrossChip, caretOutOfChip, chipSpans, composerMarkup, ghostCompletion } from "./composerMarkup";

describe("composerMarkup", () => {
  it("tints commands, mentions, inline code, links and fenced lines without changing the text", () => {
    const html = composerMarkup("/plan read @src/a.ts and `npm test` see https://x.dev/a.\n```\nfoo <b>\n```\nafter");
    expect(html).toContain('<mark class="ref ref-command ref-chip">/plan</mark>');
    expect(html).toContain('<mark class="ref ref-mention ref-chip">@src/a.ts</mark>');
    expect(html).toContain('<mark class="ref ref-code">`npm test`</mark>');
    expect(html).toContain('<mark class="ref ref-link">https://x.dev/a</mark>.');
    expect(html).toContain('<mark class="ref ref-fence">foo &lt;b&gt;</mark>');
    expect(html).not.toContain('ref-fence">after');
    const text = html.replace(/<[^>]+>/g, "").replace(/\u200b$/, "").replace(/&lt;/g, "<").replace(/&gt;/g, ">");
    expect(text).toBe("/plan read @src/a.ts and `npm test` see https://x.dev/a.\n```\nfoo <b>\n```\nafter");
  });

  it("does not mark a mention inside code or a command after the first line", () => {
    const html = composerMarkup("hello\n/notacommand `@x`");
    expect(html).not.toContain("ref-command");
    expect(html).not.toContain("ref-mention");
  });

  it("puts an escaped ghost after the text", () => {
    expect(composerMarkup("fix", " the <bug>")).toContain('<span class="ghost"> the &lt;bug&gt;</span>');
  });
});

describe("ghostCompletion", () => {
  const earlier = ["Summarise the README", "Summarise the changelog for me\nand more", "other"];
  it("completes from the newest earlier prompt, first line only", () => {
    expect(ghostCompletion("summ", earlier)).toBe("arise the changelog for me");
  });
  it("offers nothing for short drafts, commands, mentions or multi-line drafts", () => {
    expect(ghostCompletion("sum", earlier)).toBe("");
    expect(ghostCompletion("/summ", ["/summarise"])).toBe("");
    expect(ghostCompletion("look at @sr", ["look at @src"])).toBe("");
    expect(ghostCompletion("Summ\nx", earlier)).toBe("");
    expect(ghostCompletion("Summarise the README", earlier)).toBe("");
  });
});

describe("atomicTokenBefore", () => {
  it("takes a finished mention or leading command with its space", () => {
    expect(atomicTokenBefore("read @src/a.ts now", 15)).toEqual({ start: 5, end: 15 });
    expect(atomicTokenBefore("/plan ", 6)).toEqual({ start: 0, end: 6 });
  });
  it("leaves a token still being typed, a later slash and plain words", () => {
    expect(atomicTokenBefore("read @src/a.t", 13)).toBeNull();
    expect(atomicTokenBefore("use a/b ", 8)).toBeNull();
    expect(atomicTokenBefore("x /plan ", 8)).toBeNull();
    expect(atomicTokenBefore("hello ", 6)).toBeNull();
  });
});

describe("chips", () => {
  it("marks only finished references as chips", () => {
    expect(composerMarkup("/plan @notes.md and @dra")).toContain('class="ref ref-command ref-chip">/plan');
    expect(composerMarkup("/plan @notes.md and @dra")).toContain('class="ref ref-mention ref-chip">@notes.md');
    expect(composerMarkup("/plan @notes.md and @dra")).toContain('class="ref ref-mention">@dra');
    expect(composerMarkup("@a\nnext")).toContain('ref-mention ref-chip">@a');
  });

  it("lists chip spans and moves the caret across them", () => {
    const text = "/plan see @notes.md now";
    expect(chipSpans(text)).toEqual([{ start: 0, end: 5 }, { start: 10, end: 19 }]);
    expect(caretAcrossChip(text, 10, 1)).toBe(19);
    expect(caretAcrossChip(text, 19, -1)).toBe(10);
    expect(caretAcrossChip(text, 6, 1)).toBeNull();
    expect(caretOutOfChip(text, 12)).toBe(10);
    expect(caretOutOfChip(text, 17)).toBe(19);
    expect(caretOutOfChip(text, 19)).toBeNull();
  });
});
