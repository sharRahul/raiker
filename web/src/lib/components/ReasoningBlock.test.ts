import { fireEvent, render, screen } from "@testing-library/svelte";
import { describe, expect, it } from "vitest";

import ReasoningBlock from "./ReasoningBlock.svelte";

describe("ReasoningBlock", () => {
  it("opens a body the keyboard can scroll, named by its own button", async () => {
    render(ReasoningBlock, { text: "First working" });
    render(ReasoningBlock, { text: "Second working" });
    const toggles = screen.getAllByRole("button", { name: "Thinking" });
    for (const toggle of toggles) await fireEvent.click(toggle);

    const bodies = screen.getAllByRole("group", { name: "Thinking" });
    expect(bodies.map((body) => body.textContent)).toEqual(["First working", "Second working"]);
    for (const body of bodies) expect(body).toHaveAttribute("tabindex", "0");
    // One per turn in a conversation, so each button points at its own body.
    expect(toggles.map((toggle) => toggle.getAttribute("aria-controls"))).toEqual(bodies.map((body) => body.id));
    expect(new Set(bodies.map((body) => body.id)).size).toBe(2);
  });
});
