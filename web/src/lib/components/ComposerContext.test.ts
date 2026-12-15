import { fireEvent, render, screen } from "@testing-library/svelte";
import { describe, expect, it } from "vitest";
import ComposerContext from "./ComposerContext.svelte";

describe("ComposerContext", () => {
  it("says nothing about a window nothing has used yet", () => {
    render(ComposerContext, { facts: [], usedPercent: 0.2 });
    const line = screen.getByRole("button", { name: "Context for this turn" });
    expect(line).toHaveTextContent(/^Context$/);
    expect(screen.queryByText(/% context/)).toBeNull();
  });

  it("shows the figure once the turn has something in it", () => {
    render(ComposerContext, { facts: [], usedPercent: 12.4 });
    expect(screen.getByRole("button", { name: "Context for this turn: 12% context" })).toHaveTextContent("12% context");
  });

  it("renders nothing when there are no facts and no measurement", () => {
    render(ComposerContext, { facts: [], usedPercent: null });
    expect(screen.queryByRole("button", { name: /^Context for this turn/ })).toBeNull();
  });

  it("closes on its own Escape, but leaves an Escape in the prompt alone", async () => {
    const prompt = document.createElement("textarea");
    document.body.append(prompt);
    render(ComposerContext, { facts: [{ label: "Model", value: "Local" }], usedPercent: 12 });
    const trigger = screen.getByRole("button", { name: /Context for this turn/ });
    await fireEvent.click(trigger);
    expect(screen.getByRole("dialog", { name: "Context for this turn" })).toBeInTheDocument();
    prompt.focus();
    await fireEvent.keyDown(prompt, { key: "Escape" });
    expect(screen.getByRole("dialog", { name: "Context for this turn" })).toBeInTheDocument();
    expect(document.activeElement).toBe(prompt);
    trigger.focus();
    await fireEvent.keyDown(trigger, { key: "Escape" });
    expect(screen.queryByRole("dialog", { name: "Context for this turn" })).toBeNull();
    expect(document.activeElement).toBe(trigger);
    prompt.remove();
  });
});
