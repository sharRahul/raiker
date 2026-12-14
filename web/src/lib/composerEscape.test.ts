import { describe, expect, it, vi } from "vitest";
import { composerEscape } from "./composerEscape";

describe("composerEscape", () => {
  it("stops a running turn when nothing is typed", () => {
    const stop = vi.fn();
    expect(composerEscape({ input: null, draft: " ", running: true, stop, clear: vi.fn() })).toBe("stop");
    expect(stop).toHaveBeenCalledOnce();
  });
  it("does nothing on an empty idle composer", () => {
    expect(composerEscape({ input: null, draft: "", running: false, stop: vi.fn(), clear: vi.fn() })).toBe("none");
  });
  it("clears a draft only on a second Escape in quick succession", () => {
    const clear = vi.fn();
    expect(composerEscape({ input: null, draft: "hi", running: false, stop: vi.fn(), clear, now: 1000 })).toBe("armed");
    expect(composerEscape({ input: null, draft: "hi", running: false, stop: vi.fn(), clear, now: 2000 })).toBe("armed");
    expect(composerEscape({ input: null, draft: "hi", running: false, stop: vi.fn(), clear, now: 2300 })).toBe("cleared");
    expect(clear).toHaveBeenCalledOnce();
  });
});
