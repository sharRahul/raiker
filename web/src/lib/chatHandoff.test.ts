import { afterEach, describe, expect, it, vi } from "vitest";
import { COMPOSE_EVENT, handOffToChat, takeChatHandoff } from "./chatHandoff";

describe("chatHandoff", () => {
  it("tells a mounted Chat and keeps the message for one that mounts later", () => {
    const seen: unknown[] = [];
    const listen = (event: Event) => seen.push((event as CustomEvent).detail);
    window.addEventListener(COMPOSE_EVENT, listen);
    handOffToChat("  Plan my week  ");
    window.removeEventListener(COMPOSE_EVENT, listen);
    expect(seen).toEqual([{ text: "Plan my week", sessionId: null, fromHandoff: true }]);
    // Taken once: whichever side reads it first sends it, the other finds nothing.
    expect(takeChatHandoff()).toEqual({ text: "Plan my week", attachments: [] });
    expect(takeChatHandoff()).toBeNull();
  });

  it("carries files uploaded on Home with the message", () => {
    const file = { kind: "document" as const, label: "notes.pdf", detail: "PDF", attachmentId: "att_1" };
    handOffToChat("Summarise this", [file]);
    expect(takeChatHandoff()).toEqual({ text: "Summarise this", attachments: [file] });
  });

  it("ignores an empty message", () => {
    handOffToChat("   ");
    expect(takeChatHandoff()).toBeNull();
  });
});

it("restores an earlier pending message when a receiver rejects a handoff", () => {
  handOffToChat("First pending message");
  const reject = (event: Event) => event.preventDefault();
  window.addEventListener(COMPOSE_EVENT, reject);
  try {
    expect(handOffToChat("Rejected message")).toBe(false);
    expect(takeChatHandoff()).toMatchObject({ text: "First pending message" });
  } finally {
    window.removeEventListener(COMPOSE_EVENT, reject);
  }
});

describe("Home drafts across a reload", () => {
  afterEach(() => sessionStorage.clear());

  it("keeps a cancelled send in this tab's session storage without its object URL", async () => {
    const { keepHandoffOnHome } = await import("./chatHandoff");
    keepHandoffOnHome({
      text: "send later",
      attachments: [{ kind: "image", label: "a.png", detail: "", attachmentId: "att_1", previewUrl: "blob:x" }],
    });
    const stored = JSON.parse(sessionStorage.getItem("raiker.home.drafts") ?? "[]");
    expect(stored).toEqual([{ text: "send later", attachments: [{ kind: "image", label: "a.png", detail: "", attachmentId: "att_1" }] }]);
    expect(localStorage.getItem("raiker.home.drafts")).toBeNull();
  });

  it("restores drafts a previous page load kept, oldest first", async () => {
    sessionStorage.setItem("raiker.home.drafts", JSON.stringify([
      { text: "first", attachments: [] }, { text: "second", attachments: [] }, { bogus: true },
    ]));
    vi.resetModules();
    const { homeDraftCount, takeHomeDraft } = await import("./chatHandoff");
    expect(homeDraftCount()).toBe(2);
    expect(takeHomeDraft()?.text).toBe("first");
    expect(takeHomeDraft()?.text).toBe("second");
    expect(takeHomeDraft()).toBeNull();
    expect(sessionStorage.getItem("raiker.home.drafts")).toBeNull();
  });
});

it("carries the model and how the words were entered, only when Home says so", () => {
  handOffToChat("Said aloud", [], undefined, undefined, {
    model: { profileId: "ollama", model: "qwen3.5:9b" },
    voice: { dictated: true, typedBefore: false, editedAfter: false },
  });
  expect(takeChatHandoff()).toEqual({
    text: "Said aloud",
    attachments: [],
    model: { profileId: "ollama", model: "qwen3.5:9b" },
    voice: { dictated: true, typedBefore: false, editedAfter: false },
  });
});
