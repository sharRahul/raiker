import { afterEach, describe, expect, it } from "vitest";
import { explain } from "./explain";

const at = (id: string) => document.getElementById(id)!;

describe("explain", () => {
  afterEach(() => {
    document.body.innerHTML = "";
  });

  it("folds explanations behind one button beside their heading", () => {
    document.body.innerHTML = `<section><h3>Theme</h3><p id="a">One</p><p id="b">Two</p></section>`;
    const first = explain(at("a"));
    const second = explain(at("b"));
    const button = document.querySelector<HTMLButtonElement>("h3 button")!;
    expect(document.querySelectorAll("button")).toHaveLength(1);
    expect(button).toHaveAccessibleName("About Theme");
    expect(document.querySelector("h3")).toHaveAccessibleName("Theme");
    expect(button).toHaveAttribute("aria-controls", "a b");
    expect(at("a")).toHaveAttribute("data-folded");
    button.click();
    expect(button).toHaveAttribute("aria-expanded", "true");
    expect(at("a")).not.toHaveAttribute("data-folded");
    expect(at("b")).not.toHaveAttribute("data-folded");
    second.destroy();
    expect(button.isConnected).toBe(true);
    first.destroy();
    expect(button.isConnected).toBe(false);
  });

  it("sits beside a field's own name without joining it", () => {
    document.body.innerHTML = `<label><span>Time zone</span><small id="a">Used by schedules.</small><select id="s"></select></label>`;
    explain(at("a"));
    expect(document.querySelector("label > span > button")).toHaveAccessibleName("About Time zone");
    expect(at("s")).toHaveAccessibleName("Time zone");
  });

  it("stands in its place when there is no heading", () => {
    document.body.innerHTML = `<section><p>Memory is on. <span id="a">Raiker keeps facts.</span></p></section>`;
    explain(at("a"));
    expect(at("a").previousElementSibling).toHaveAccessibleName("More about this");
  });
});
