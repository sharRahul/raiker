// Theme controller: light / dark / system. The choice is a UI preference (not a
// secret), so persisting it in localStorage is fine — unlike the bearer token,
// which stays memory-only. "system" removes the data-theme attribute so the
// prefers-color-scheme CSS in app.css applies.

import { writable } from "svelte/store";

export type ThemeChoice = "light" | "dark" | "system";

export const THEME_STORAGE_KEY = "raiker.theme";
const CHOICES: readonly ThemeChoice[] = ["light", "dark", "system"];

export function isThemeChoice(value: unknown): value is ThemeChoice {
  return typeof value === "string" && (CHOICES as readonly string[]).includes(value);
}

export function loadThemeChoice(): ThemeChoice {
  try {
    const stored = window.localStorage.getItem(THEME_STORAGE_KEY);
    return isThemeChoice(stored) ? stored : "system";
  } catch {
    return "system";
  }
}

export function applyTheme(choice: ThemeChoice): void {
  currentTheme = choice;
  refreshIcon();
  const root = document.documentElement;
  if (choice === "system") {
    delete root.dataset.theme;
  } else {
    root.dataset.theme = choice;
  }
}

export function saveThemeChoice(choice: ThemeChoice): void {
  try {
    if (choice === "system") {
      window.localStorage.removeItem(THEME_STORAGE_KEY);
    } else {
      window.localStorage.setItem(THEME_STORAGE_KEY, choice);
    }
  } catch {
    // Storage unavailable (private mode): the theme still applies for this session.
  }
}

/** Resolve the theme actually rendered right now (system → media query). */
export function resolvedTheme(choice: ThemeChoice): "light" | "dark" {
  if (choice !== "system") return choice;
  try {
    return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  } catch {
    return "light";
  }
}

export type IconChoice = "theme" | "light" | "dark";
const ICON_KEY = "raiker.icon";
let currentTheme = loadThemeChoice();
let iconChoice = loadIconChoice();
export const iconTheme = writable(iconChoice === "theme" ? resolvedTheme(currentTheme) : iconChoice);

export function ravenUrl(tone: "light" | "dark"): string {
  return tone === "light" ? "/raiker-mark.png?v=raven2" : "/raiker-mark-dark.png?v=raven2";
}

export function loadIconChoice(): IconChoice {
  try {
    const value = window.localStorage.getItem(ICON_KEY);
    if (value === "light" || value === "dark") return value;
  } catch {
    // Storage is optional.
  }
  return "theme";
}

export function saveIconChoice(choice: IconChoice): void {
  try {
    if (choice === "theme") window.localStorage.removeItem(ICON_KEY);
    else window.localStorage.setItem(ICON_KEY, choice);
  } catch {
    // The preview still works for this session.
  }
}

export function applyIconChoice(choice: IconChoice): void {
  iconChoice = choice;
  refreshIcon();
}

function refreshIcon(): void {
  iconTheme.set(iconChoice === "theme" ? resolvedTheme(currentTheme) : iconChoice);
}

export function startIconTheme(): () => void {
  const media = window.matchMedia?.("(prefers-color-scheme: dark)");
  media?.addEventListener("change", refreshIcon);
  const stop = iconTheme.subscribe((tone) => {
    for (const link of document.querySelectorAll<HTMLLinkElement>('link[rel="icon"][type="image/png"]')) {
      link.media = link.href.includes("favicon-dark-") === (tone === "dark") ? "all" : "not all";
    }
  });
  return () => {
    media?.removeEventListener("change", refreshIcon);
    stop();
  };
}
