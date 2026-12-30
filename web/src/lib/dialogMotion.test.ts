// A closing dialog gives the page and focus back at once; only the picture lingers.
import { afterEach, describe, expect, it, vi } from "vitest";
import { leaveDialog, leaveSurface, onDialogLeave, returnFocusTo } from "./dialogMotion";

function add<K extends keyof HTMLElementTagNameMap>(tag: K, parent: Element = document.body): HTMLElementTagNameMap[K] {
  return parent.appendChild(document.createElement(tag));
}
afterEach(() => document.body.replaceChildren());

describe("dialog motion", () => {
  it("hands back once, whether the exit or the unmount comes first", () => {
    const dialog = add("dialog");
    const release = vi.fn();
    const once = onDialogLeave(dialog, release);
    dialog.setAttribute("open", "");
    leaveDialog(dialog);
    expect(dialog.hasAttribute("open")).toBe(false);
    once();
    expect(release).toHaveBeenCalledTimes(1);
  });

  it("hands back for a dialog inside the scrim that is leaving", () => {
    const scrim = add("div");
    const dialog = add("div", scrim);
    dialog.setAttribute("role", "dialog");
    const release = vi.fn();
    onDialogLeave(dialog, release);
    expect(leaveSurface(scrim).css(0.5)).toBe("opacity:0.5");
    expect(release).toHaveBeenCalledTimes(1);
  });

  it("returns focus to the opener, but never takes it from a control that has it", () => {
    const opener = add("button");
    const dialog = add("div");
    const inside = add("button", dialog);
    const elsewhere = add("button");
    inside.focus();
    returnFocusTo(opener, dialog);
    expect(document.activeElement).toBe(opener);
    elsewhere.focus();
    returnFocusTo(opener, dialog);
    expect(document.activeElement).toBe(elsewhere);
    opener.remove();
    expect(() => returnFocusTo(opener, dialog)).not.toThrow();
  });

  it("ends the fade before the next press reaches the page", () => {
    const menu = add("div");
    const next = add("button");
    const order: string[] = [];
    // Two animations in turn, as Svelte draws an exit.
    let running: Partial<Animation> = {
      onfinish: () => { running = { onfinish: () => { order.push("gone"); menu.remove(); } }; },
    };
    Object.assign(menu, { animate: vi.fn(), getAnimations: () => [running] });
    next.addEventListener("pointerdown", () => order.push("press"));
    leaveSurface(menu);
    expect(menu.isConnected).toBe(true);
    next.dispatchEvent(new Event("pointerdown", { bubbles: true }));
    expect(order).toEqual(["gone", "press"]);
  });
});
