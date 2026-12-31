import { describe, expect, it } from "vitest";
import { carryWorkDraft, workDraft } from "./workDraft.svelte";

describe("composer drafts", () => {
  it("preserves separate drafts for each workspace and project", () => {
    const chat = workDraft("a", "chat");
    chat.text = "Keep draft\nwith whitespace  ";
    workDraft("a", "build").text = "Build draft";
    workDraft("a", "design").text = "Design draft";
    expect(workDraft("a", "chat").text).toBe("Keep draft\nwith whitespace  ");
    expect(workDraft("a", "build").text).toBe("Build draft");
    expect(workDraft("a", "design").text).toBe("Design draft");
    expect(workDraft("b", "chat").text).toBe("");
  });

  it("moves an unsent message to the project chosen for it", () => {
    workDraft("", "build").text = "Add a page";
    carryWorkDraft("", "carry", "build");
    expect(workDraft("carry", "build").text).toBe("Add a page");
    expect(workDraft("", "build").text).toBe("");
  });

  it("overwrites no message already waiting in that project", () => {
    workDraft("one", "design").text = "First";
    workDraft("two", "design").text = "Second";
    carryWorkDraft("one", "two", "design");
    carryWorkDraft("one", "one", "design");
    expect(workDraft("one", "design").text).toBe("First");
    expect(workDraft("two", "design").text).toBe("Second");
  });
});
