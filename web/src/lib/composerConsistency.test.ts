import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";

/**
 * 2026-12-30 — Home had a composer of its own, Tasks put its model on the
 * right, Design began with a loose image button, and there were four send
 * buttons. These keep the five pages on one frame, one order and one action.
 */
const SRC = resolve(process.cwd(), "src", "lib");
/** A Windows checkout has CRLF endings; the patterns below expect LF. */
const read = (path: string) => readFileSync(resolve(SRC, path), "utf8").replace(/\r\n/g, "\n");
const PAGES = [
  "components/HomeComposer.svelte",
  "views/ChatView.svelte",
  "views/BuildView.svelte",
  "views/DesignView.svelte",
  "views/TasksView.svelte",
];
/** Left to right. A page may leave one out; none may reorder them. */
const LEFT = [
  /<ComposerActionMenu\s+kind="add"/,
  /<ComposerActionMenu\s+kind="tools"/,
  /<ComposerContext\b/,
  /<(ProfileChip|BuildModePicker|TaskScheduleMenu)\b/,
  /<ModelPicker\b/,
];

describe.each(PAGES)("%s", (page) => {
  const source = read(page);
  const from = source.lastIndexOf("<Composer\n");
  const composer = source.slice(from, source.indexOf("</Composer>", from));
  const right = composer.indexOf("{#snippet right()}");
  const left = composer.slice(composer.indexOf("{#snippet left()}"), right);

  it("uses the shared frame with its controls in the shared order", () => {
    expect(from).toBeGreaterThan(-1);
    const found = LEFT.map((control) => left.search(control)).filter((at) => at >= 0);
    expect(found.length).toBeGreaterThanOrEqual(4);
    expect(found).toEqual([...found].sort((a, b) => a - b));
  });

  it("ends in dictation and then the one send button", () => {
    const actions = composer.slice(right, composer.indexOf("{/snippet}", right));
    expect(actions).toMatch(/<VoiceDictationControl[\s\S]*<(SendButton|RunSendButton)\b/);
    expect(actions).not.toMatch(/type="submit"/);
  });

  it("says where the message goes", () => {
    expect(composer).toContain("<DataLocationLine");
  });
});

it("keeps a pop-up's text free to wrap inside the bar", () => {
  // `nowrap` on the bar's children was inherited by the mode pop-up, whose
  // sentences then ran 258 px outside it.
  const source = read("components/Composer.svelte");
  expect(source).toMatch(/\.bar-left > :global\(\* > button\) \{ white-space: nowrap; \}/);
  expect(source.match(/\.bar-left[^{]*\{[^}]*white-space: nowrap/g)).toHaveLength(1);
});
