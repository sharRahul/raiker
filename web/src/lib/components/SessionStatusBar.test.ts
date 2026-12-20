import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/svelte";
import SessionStatusBar from "./SessionStatusBar.svelte";

describe("SessionStatusBar", () => {
  it("shows the model, how full the context is and the cache, on one line", () => {
    render(SessionStatusBar, {
      props: {
        model: "gpt-5.4-mini",
        contextPercent: 12.4,
        usage: { session_input_tokens: 1000, session_cache_read_tokens: 640 } as never,
      },
    });
    const bar = screen.getByLabelText("Conversation status");
    expect(bar.textContent).toContain("Context 12%");
    expect(bar.textContent).toContain("Cache 64%");
  });
  it("leaves out what is not known", () => {
    render(SessionStatusBar, { props: { model: "gpt-5.4-mini", contextPercent: null, usage: null } });
    const bar = screen.getByLabelText("Conversation status");
    expect(bar.textContent).not.toContain("Context");
    expect(bar.textContent).not.toContain("Cache");
  });
  it("shows a token count when the window size is not known", () => {
    render(SessionStatusBar, { props: { model: "gpt-5.4-mini", contextPercent: null, usage: null, usedTokens: 3200 } });
    expect(screen.getByLabelText("Conversation status").textContent).toContain("Context 3.2k tokens");
  });
});
