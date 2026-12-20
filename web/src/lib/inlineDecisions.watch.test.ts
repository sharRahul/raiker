import { afterEach, expect, it, vi } from "vitest";
import { inlineDecisions, resetInlineDecisions, shownInline, shownInlineNow } from "./inlineDecisions.svelte";

afterEach(() => {
  resetInlineDecisions();
  vi.unstubAllGlobals();
});

it("re-asks when a card mounted before layout becomes visible", () => {
  let notify: (() => void) | null = null;
  vi.stubGlobal(
    "ResizeObserver",
    class {
      constructor(callback: () => void) {
        notify = callback;
      }
      observe() {}
      disconnect() {}
    },
  );
  const node = document.createElement("section");
  document.body.append(node);
  let visible = false;
  node.getClientRects = () => (visible ? [{}] : []) as unknown as DOMRectList;

  const action = shownInline(node, "ap_1");
  expect(shownInlineNow("ap_1")).toBe(false);

  const before = inlineDecisions.version;
  visible = true;
  notify!();
  expect(inlineDecisions.version).toBeGreaterThan(before);
  expect(shownInlineNow("ap_1")).toBe(true);

  action.destroy();
  expect(shownInlineNow("ap_1")).toBe(false);
  node.remove();
});

it("reports that the page shows a decision of its own, for any approval", async () => {
  const { anyShownInlineNow } = await import("./inlineDecisions.svelte");
  const node = document.createElement("section");
  document.body.append(node);
  node.getClientRects = () => [{}] as unknown as DOMRectList;
  expect(anyShownInlineNow()).toBe(false);
  const action = shownInline(node, "ap_here");
  expect(anyShownInlineNow()).toBe(true);
  action.destroy();
  expect(anyShownInlineNow()).toBe(false);
  node.remove();
});
