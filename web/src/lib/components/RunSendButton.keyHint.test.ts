import { render, screen } from "@testing-library/svelte";
import { describe, expect, it } from "vitest";
import RunSendButton from "./RunSendButton.svelte";
import { sendKeyGlyph } from "../sendKey";

const control = { ready: true, busy: false, stopping: false, pausing: false, frozen: false } as never;

describe("Send button key (2026-12-13)", () => {
  it("prints the send key on the button without changing its name", () => {
    render(RunSendButton, { props: { streaming: false, hasText: true, control, keyHint: sendKeyGlyph("enter") } });
    const button = screen.getByRole("button", { name: "Send" });
    expect(button).toHaveTextContent(/Send\s*↵/);
  });

  it("names the modifier when Ctrl + Enter sends", () => {
    expect(sendKeyGlyph("mod_enter")).toMatch(/^(Ctrl|⌘) ↵$/);
  });
});
