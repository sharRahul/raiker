import { get } from "svelte/store";
import { afterEach, describe, expect, it, vi } from "vitest";
import {
  applyIconChoice,
  iconTheme,
  loadIconChoice,
  startIconTheme,
  applyTheme,
  isThemeChoice,
  loadThemeChoice,
  resolvedTheme,
  saveThemeChoice,
  THEME_STORAGE_KEY,
} from "./theme";

afterEach(() => {
  vi.unstubAllGlobals();
  applyIconChoice("theme");
  applyTheme("system");
  window.localStorage.clear();
  delete document.documentElement.dataset.theme;
});

describe("theme controller", () => {
  it("validates theme choices", () => {
    expect(isThemeChoice("light")).toBe(true);
    expect(isThemeChoice("dark")).toBe(true);
    expect(isThemeChoice("system")).toBe(true);
    expect(isThemeChoice("neon")).toBe(false);
    expect(isThemeChoice(null)).toBe(false);
  });

  it("defaults to system when nothing is stored or the value is invalid", () => {
    expect(loadThemeChoice()).toBe("system");
    window.localStorage.setItem(THEME_STORAGE_KEY, "bogus");
    expect(loadThemeChoice()).toBe("system");
  });

  it("applies an explicit theme via data-theme and removes it for system", () => {
    applyTheme("dark");
    expect(document.documentElement.dataset.theme).toBe("dark");
    applyTheme("light");
    expect(document.documentElement.dataset.theme).toBe("light");
    applyTheme("system");
    expect(document.documentElement.dataset.theme).toBeUndefined();
  });

  it("persists explicit choices and clears storage for system", () => {
    saveThemeChoice("dark");
    expect(window.localStorage.getItem(THEME_STORAGE_KEY)).toBe("dark");
    expect(loadThemeChoice()).toBe("dark");
    saveThemeChoice("system");
    expect(window.localStorage.getItem(THEME_STORAGE_KEY)).toBeNull();
  });

  it("resolves explicit choices to themselves", () => {
    expect(resolvedTheme("light")).toBe("light");
    expect(resolvedTheme("dark")).toBe("dark");
  });
});

describe("Raiker icon", () => {
  it("follows device changes only when both theme and icon allow them", () => {
    const media = Object.assign(new EventTarget(), { matches: false });
    vi.stubGlobal("matchMedia", () => media);
    const stop = startIconTheme();
    try {
      applyTheme("system");
      expect(get(iconTheme)).toBe("light");
      media.matches = true;
      media.dispatchEvent(new Event("change"));
      expect(get(iconTheme)).toBe("dark");
      applyTheme("light");
      expect(get(iconTheme)).toBe("light");
      applyIconChoice("dark");
      media.matches = false;
      media.dispatchEvent(new Event("change"));
      expect(get(iconTheme)).toBe("dark");
      applyIconChoice("theme");
      expect(get(iconTheme)).toBe("light");
    } finally {
      stop();
    }
  });

  it("falls back to following the theme for an unknown saved option", () => {
    window.localStorage.setItem("raiker.icon", "unknown");
    expect(loadIconChoice()).toBe("theme");
  });
});

describe("the browser tab icon", () => {
  it("never declares the fixed .ico as any size, which outranks the light and dark icons", async () => {
    const { default: page } = await import("../../index.html?raw");
    const links = [...new DOMParser().parseFromString(page, "text/html").querySelectorAll('link[rel="icon"]')];
    expect(links.find((link) => link.getAttribute("href")?.startsWith("/favicon.ico"))?.getAttribute("sizes")).toBe("48x48");
    expect(links.filter((link) => link.getAttribute("media"))).toHaveLength(4);
  });
});
