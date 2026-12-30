import { afterEach, describe, expect, it, vi } from "vitest";
import { dropKeyboard, roomAbove, watchKeyboard } from "./keyboardRoom";

afterEach(() => vi.unstubAllGlobals());

describe("keyboardRoom", () => {
  it("knows a keyboard from a browser bar and from a zoomed page", () => {
    expect(roomAbove({ height: 440, pageTop: 90, scale: 1 }, 800)).toEqual({ height: 440, top: 90 });
    expect(roomAbove({ height: 740, pageTop: 0, scale: 1 }, 800)).toBeNull();
    expect(roomAbove({ height: 400, pageTop: 100, scale: 2 }, 800)).toBeNull();
  });

  it("gives the shell the visible height and place while the keyboard is up, then lets go", () => {
    const view = Object.assign(new EventTarget(), { height: 400, pageTop: 120, scale: 1 });
    vi.stubGlobal("visualViewport", view);
    const root = document.documentElement.style;
    vi.stubGlobal("scrollTo", vi.fn());
    const stop = watchKeyboard();
    view.dispatchEvent(new Event("scroll"));
    expect(root.getPropertyValue("--view-h")).toBe("400px");
    expect(root.getPropertyValue("--view-top")).toBe("120px");
    expect(document.documentElement.dataset.tight).toBeUndefined();
    view.height = window.innerHeight;
    view.dispatchEvent(new Event("resize"));
    expect(root.getPropertyValue("--view-h")).toBe("");
    stop();
  });

  it("puts the keyboard away after sending only when one is on the screen", () => {
    const box = document.body.appendChild(document.createElement("textarea"));
    box.focus();
    dropKeyboard();
    expect(document.activeElement).toBe(box);
    document.documentElement.style.setProperty("--view-h", "400px");
    dropKeyboard();
    expect(document.activeElement).toBe(document.body);
    document.documentElement.style.removeProperty("--view-h");
    box.remove();
  });

  it("puts the composer on one line on a sideways phone until the box is left", async () => {
    const view = Object.assign(new EventTarget(), { height: 334, pageTop: 68, scale: 1 });
    vi.stubGlobal("visualViewport", view);
    vi.stubGlobal("innerHeight", 402);
    const scrollTo = vi.fn();
    vi.stubGlobal("scrollTo", scrollTo);
    const form = document.body.appendChild(document.createElement("form"));
    form.className = "composer";
    const box = form.appendChild(document.createElement("textarea"));
    const stop = watchKeyboard();
    const root = document.documentElement;
    view.dispatchEvent(new Event("resize"));
    expect(root.dataset.tight).toBeUndefined();
    box.focus();
    view.dispatchEvent(new Event("resize"));
    expect(root.dataset.tight).toBe("");
    expect(scrollTo).toHaveBeenCalledWith(0, 0);
    // The height comes back while the keyboard is still up.
    Object.assign(view, { height: 402, pageTop: 0 });
    view.dispatchEvent(new Event("resize"));
    expect(root.dataset.tight).toBe("");
    dropKeyboard();
    await new Promise((done) => setTimeout(done, 5));
    expect(root.dataset.tight).toBeUndefined();
    stop();
    form.remove();
  });

  it("puts a phone's keyboard away when the phone is turned, and leaves a tablet's", () => {
    vi.stubGlobal("visualViewport", Object.assign(new EventTarget(), { height: 800, pageTop: 0, scale: 1 }));
    const box = document.body.appendChild(document.createElement("textarea"));
    const stop = watchKeyboard();
    box.focus();
    vi.stubGlobal("screen", { width: 820, height: 1180 });
    window.dispatchEvent(new Event("orientationchange"));
    expect(document.activeElement).toBe(box);
    vi.stubGlobal("screen", { width: 402, height: 874 });
    window.dispatchEvent(new Event("orientationchange"));
    expect(document.activeElement).toBe(document.body);
    stop();
    box.remove();
  });
});
