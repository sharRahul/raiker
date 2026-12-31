// The compact (below split-view) layout of the two conversation surfaces.
//
// Chat, Build and Design pin their composer to the bottom of the room the shell
// gives them by sizing from `--content-h`, at every width. Chat and Design used
// to let the page grow below the split-view breakpoint instead, so a long
// conversation opened with its composer thousands of pixels below the window.
//
// This reads the component source rather than a rendered page because jsdom
// applies no media queries: the rule is only observable in a real browser at a
// real width, and the mocked Playwright suite covers it there.
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";

const STACKED = /@media \(max-width: 63\.9rem\)\s*\{([\s\S]*?)\n {2}\}/;

/** The one composer frame every conversation surface renders. */
function composerSource(): string {
  return readFileSync(
    resolve(process.cwd(), "src", "lib", "components", "Composer.svelte"),
    "utf8",
  );
}

function stackedBlock(view: string): string {
  const source = readFileSync(resolve(process.cwd(), "src", "lib", "views", view), "utf8");
  const match = STACKED.exec(source);
  expect(match, `${view} has no split-view breakpoint block`).not.toBeNull();
  return match![1];
}

describe("stacked conversation layout", () => {
  it("scrolls the transcript, never the page, so the composer stays in view", () => {
    for (const view of ["ChatView.svelte", "BuildView.svelte", "DesignView.svelte"]) {
      const source = readFileSync(resolve(process.cwd(), "src", "lib", "views", view), "utf8");
      const styles = source.slice(source.indexOf("<style>")).replace(/@media print \{[\s\S]*?\n {2}\}/, "");
      expect(styles, view).toMatch(/height: var\(--content-h\);/);
      expect(styles, view).toMatch(/\.thread \{[^}]*position: relative;[^}]*overflow-y: auto;/);
      expect(styles, view).not.toMatch(/overflow-y: visible/);
      expect(styles, view).not.toMatch(/min-height: var\(--content-h\)/);
    }
  });

  it("keeps the plan on the composer, below the transcript", () => {
    for (const view of ["ChatView.svelte", "BuildView.svelte"]) {
      const source = readFileSync(resolve(process.cwd(), "src", "lib", "views", view), "utf8");
      const plan = source.indexOf('<div class="plan-slot">');
      expect(plan, view).toBeGreaterThan(source.indexOf('<div class="thread"'));
      expect(plan, view).toBeLessThan(source.indexOf("<Composer\n"));
    }
  });

  it("opens Chat's background work over the right edge on a narrow window", () => {
    const block = stackedBlock("ChatView.svelte");
    expect(block).toMatch(/\.rail-slot \{[\s\S]*?position: fixed;[\s\S]*?inset: 0 0 0 auto;/);
    expect(block).toMatch(/\.rail-scrim \{ display: block; \}/);
  });

  it("keeps Build bounded while background work floats as a drawer", () => {
    const block = stackedBlock("BuildView.svelte");
    expect(block).toMatch(/\.build,[\s\S]*?height: var\(--content-h\);/);
    expect(block).toMatch(/\.rail-slot\.drawer \{[\s\S]*?position: fixed;/);
    expect(block).toMatch(/\.rail-slot\.drawer \{[\s\S]*?inset: 0 0 0 auto;/);
  });

  it("defines the compact composer grammar once, in the shared composer", () => {
    const source = composerSource();
    expect(source).toMatch(/\.composer-card \{[\s\S]*?padding: 0\.55rem 0\.6rem;/);
    // Wrap, not nowrap. `nowrap` plus a `display: none` per control is how
    // Build came to print "Select a project to start." under a bar with no
    // project picker in it, and how the model control became an empty circle
    // in both composers below 1024px.
    expect(source).toMatch(/\.composer-bar \{[^}]*flex-wrap: wrap;/);
    expect(source).toMatch(/:global\(\.composer-card \.send\) \{[^}]*width: var\(--control\);/);
    // 2026-12-30 — it follows the composer's own width. A side panel narrows
    // the composer while the window stays wide.
    expect(source).toMatch(/container: composer \/ inline-size;/);
    expect(source).not.toMatch(/@media \(max-width/);
    // FIXED-735 — the label is hidden visually and stays the button's name.
    expect(source).toMatch(/:global\(\.composer-card \.send-label\) \{[\s\S]*?clip: rect\(0 0 0 0\);/);
    expect(source).toMatch(/\.shortcut-hint/);
  });

  it("leaves no view with its own copy of the composer frame", () => {
    // The grammar above was previously asserted in each view, which guarded the
    // duplication rather than removing it — and the two copies had already
    // drifted (`.prompt-input` in one, `.composer-card textarea` in the other;
    // the compact model-control rules in Chat and nowhere else). One definition
    // is the stronger property, so this asserts the copies are gone.
    for (const view of ["ChatView.svelte", "BuildView.svelte", "DesignView.svelte", "TasksView.svelte"]) {
      const source = readFileSync(resolve(process.cwd(), "src", "lib", "views", view), "utf8");
      const styles = source.slice(source.indexOf("<style>"));
      for (const owned of [".composer-card {", ".composer-bar {", ".prompt-input {", ".bar-left {", ".bar-right {"]) {
        expect(styles, `${view} redefines ${owned}`).not.toContain(`\n  ${owned}`);
      }
    }
  });

  it("removes Build-only secondary chrome from the default compact surface", () => {
    const source = readFileSync(resolve(process.cwd(), "src", "lib", "views", "BuildView.svelte"), "utf8");
    expect(source).toMatch(/:global\(\.command-pane:not\(\.expanded\)\) \{ display: none; \}/);
    expect(source).toMatch(/\.standing-wide \{ display: none; \}/);
    expect(source).toContain("Some actions are restricted.");
    expect(source).toContain("standingNeedsAttention");
    // What gates sending is not secondary chrome. The project picker stays.
    expect(source).not.toMatch(/\.project-picker,[^\n]*display: none/);
  });

  it("keeps the provider logo on the compact model control", () => {
    // `> span` hid the logo along with the label, because the logo is a span
    // and not an svg — so below 1024px the model control was an empty circle
    // and no narrow window said which model would answer.
    const source = composerSource();
    expect(source).toMatch(
      /\.model-trigger,[^\n]*\) > span:not\(\.provider-logo\)\)/,
    );
    expect(source).not.toMatch(/:global\(\.composer-card \.model-trigger > span\),/);
  });
});
