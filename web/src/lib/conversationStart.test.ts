import { afterEach, describe, expect, it, vi } from "vitest";
import { newConversationRequestFromHash, requestNewConversation } from "./conversationStart";

describe("requestNewConversation", () => {
  afterEach(() => { vi.unstubAllGlobals(); window.location.hash = ""; });

  it("opens a new chat on a page that is not secure", () => {
    vi.stubGlobal("crypto", {});
    requestNewConversation("chat");
    expect(window.location.hash).toMatch(/^#\/new-chat\?new=/);
    expect(newConversationRequestFromHash(window.location.hash)).toBeTruthy();
  });

  it("asks for a different conversation each time", () => {
    requestNewConversation("build");
    const first = window.location.hash;
    requestNewConversation("build");
    expect(window.location.hash).not.toBe(first);
  });
});
