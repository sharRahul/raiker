import { describe, expect, it } from "vitest";
import { DraftUndo } from "./composerUndo";

describe("DraftUndo", () => {
  it("takes back a view's replacement and redoes it", () => {
    const undo = new DraftUndo();
    undo.record("fix the", "Run the tests and fix the first failure.");
    expect(undo.undo("Run the tests and fix the first failure.")).toBe("fix the");
    expect(undo.redo("fix the")).toBe("Run the tests and fix the first failure.");
  });

  it("steps back through several replacements in order", () => {
    const undo = new DraftUndo();
    undo.record("", "/plan");
    undo.record("/plan", "/plan @src/a.ts");
    expect(undo.undo("/plan @src/a.ts")).toBe("/plan");
    expect(undo.undo("/plan")).toBe("");
  });

  it("leaves typing to the browser once the draft moved on", () => {
    const undo = new DraftUndo();
    undo.record("a", "a starter");
    expect(undo.undo("a starter, edited")).toBeNull();
  });

  it("does not record a send or clear", () => {
    const undo = new DraftUndo();
    undo.record("sent words", "");
    expect(undo.undo("")).toBeNull();
  });
});
