import { fireEvent, render, screen } from "@testing-library/svelte";
import { describe, expect, it } from "vitest";
import ComposerFixture from "./ComposerFixture.svelte";

it("expands the prompt to its content and caps it at five lines", async () => {
  render(ComposerFixture);
  const input = screen.getByLabelText("Prompt") as HTMLTextAreaElement;
  Object.defineProperty(input, "scrollHeight", { configurable: true, value: 90 });
  await fireEvent.input(input, { target: { value: "A longer prompt" } });
  expect(input.style.height).toBe("90px");
  Object.defineProperty(input, "scrollHeight", { configurable: true, value: 900 });
  await fireEvent.input(input, { target: { value: "An even longer prompt" } });
  // jsdom has no line height, so the default five-line cap applies.
  expect(input.style.height).toBe("112px");
  expect(input.style.maxHeight).toBe("112px");
});

it("says what a drop adds inside a visible zone", () => {
  render(ComposerFixture, { dropActive: true });
  expect(screen.getByRole("status")).toHaveTextContent("Drop documents, data files or images here to add them as context");
});

it("turns amber and says why when the context guardrail is set", () => {
  render(ComposerFixture, { contextWarning: "Input exceeds 80% of the model's context window." });
  expect(screen.getByRole("group")).toHaveClass("context-warn");
  expect(screen.getByRole("status")).toHaveTextContent("exceeds 80%");
});

describe("resting and open", () => {
  const form = () => screen.getByRole("group", { name: "Test composer" }).closest("form")!;
  const settle = () => new Promise((resolve) => setTimeout(resolve, 5));
  /** A real press: down, focus moves, up, click. */
  async function press(target: HTMLElement) {
    await fireEvent.pointerDown(target);
    target.focus();
    await fireEvent.pointerUp(target);
    await fireEvent.click(target);
    await settle();
  }

  it("rests until it is clicked, and rests again when left empty", async () => {
    render(ComposerFixture);
    expect(form()).toHaveClass("resting");
    await press(screen.getByLabelText("Prompt"));
    expect(form()).not.toHaveClass("resting");
    await press(screen.getByRole("button", { name: "Elsewhere" }));
    expect(form()).toHaveClass("resting");
  });

  it("does not move under the pointer before the click lands", async () => {
    render(ComposerFixture);
    const tools = screen.getByRole("button", { name: "Tools" });
    await fireEvent.pointerDown(tools);
    tools.focus();
    expect(form()).toHaveClass("resting");
    await fireEvent.pointerUp(tools);
    await fireEvent.click(tools);
    expect(form()).not.toHaveClass("resting");

    const elsewhere = screen.getByRole("button", { name: "Elsewhere" });
    await fireEvent.pointerDown(elsewhere);
    elsewhere.focus();
    await settle();
    expect(form()).not.toHaveClass("resting");
    await fireEvent.pointerUp(elsewhere);
    await settle();
    expect(form()).toHaveClass("resting");
  });

  it("opens for Tab and for the first letter, but not for focus the page set", async () => {
    render(ComposerFixture);
    const prompt = screen.getByLabelText("Prompt");
    prompt.focus();
    await settle();
    expect(form()).toHaveClass("resting");
    await fireEvent.input(prompt, { target: { value: "H" } });
    expect(form()).not.toHaveClass("resting");
    await fireEvent.input(prompt, { target: { value: "" } });
    prompt.blur();
    await fireEvent.keyDown(document.body, { key: "Tab" });
    prompt.focus();
    await settle();
    expect(form()).not.toHaveClass("resting");
  });

  it("never hides a draft when it is left", async () => {
    render(ComposerFixture);
    const prompt = screen.getByLabelText("Prompt");
    await press(prompt);
    await fireEvent.input(prompt, { target: { value: "Half a thought" } });
    await press(screen.getByRole("button", { name: "Elsewhere" }));
    expect(form()).not.toHaveClass("resting");
  });

  it("stays open for work in progress, and rests while a turn runs and when it ends", async () => {
    const { rerender } = render(ComposerFixture, { keepOpen: true });
    expect(form()).not.toHaveClass("resting");
    screen.getByLabelText("Prompt").focus();
    await rerender({ keepOpen: false, turnActive: true });
    expect(form()).toHaveClass("resting", "working");
    await rerender({ keepOpen: false, turnActive: false });
    expect(form()).toHaveClass("resting");
  });

  it("rests once the message is sent, but not when the owner clears the box", async () => {
    const { rerender } = render(ComposerFixture);
    const prompt = screen.getByLabelText("Prompt");
    await press(prompt);
    await fireEvent.input(prompt, { target: { value: "Fix it" } });
    await fireEvent.input(prompt, { target: { value: "" } });
    expect(form()).not.toHaveClass("resting");
    await fireEvent.input(prompt, { target: { value: "Fix it" } });
    await rerender({ value: "" });
    expect(form()).toHaveClass("resting");
    expect(document.activeElement).toBe(prompt);
  });

  it("does not fold up on someone who clicked in while the answer was written", async () => {
    const { rerender } = render(ComposerFixture, { turnActive: true });
    await press(screen.getByLabelText("Prompt"));
    await rerender({ turnActive: false });
    expect(form()).not.toHaveClass("resting");
    await rerender({ turnActive: true });
    await rerender({ turnActive: false });
    expect(form()).toHaveClass("resting");
  });
});
