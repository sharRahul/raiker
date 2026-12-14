import { describe, expect, it } from "vitest";
import { PromptHistory } from "./composerHistory";

const at = (n: number) => ({ start: n, end: n });

describe("PromptHistory", () => {
  it("steps back through sent prompts and returns the held draft", () => {
    const h = new PromptHistory();
    const sent = ["first", "second"];
    expect(h.step("ArrowUp", sent, "wip", at(0))).toBe("second");
    expect(h.step("ArrowUp", sent, "second", at(0))).toBe("first");
    expect(h.step("ArrowUp", sent, "first", at(0))).toBeNull();
    expect(h.step("ArrowDown", sent, "first", at(5))).toBe("second");
    expect(h.step("ArrowDown", sent, "second", at(6))).toBe("wip");
  });
  it("leaves the caret alone inside a multi-line draft", () => {
    const h = new PromptHistory();
    expect(h.step("ArrowUp", ["a"], "line one\nline two", at(12))).toBeNull();
  });
  it("treats an edited recall as the new draft", () => {
    const h = new PromptHistory();
    expect(h.step("ArrowUp", ["a", "b"], "", at(0))).toBe("b");
    expect(h.step("ArrowDown", ["a", "b"], "b edited", at(8))).toBeNull();
  });
});
