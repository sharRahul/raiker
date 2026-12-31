/** The accent colour, kept on this device beside the theme. Blue is the default. */
export const ACCENTS = [
  { value: "blue", label: "Blue" },
  { value: "green", label: "Green" },
  { value: "violet", label: "Violet" },
  { value: "rose", label: "Rose" },
] as const;
export type Accent = (typeof ACCENTS)[number]["value"];

export const ACCENT_STORAGE_KEY = "raiker.accent";

export function loadAccent(): Accent {
  try {
    const stored = window.localStorage.getItem(ACCENT_STORAGE_KEY);
    return ACCENTS.find((accent) => accent.value === stored)?.value ?? "blue";
  } catch {
    return "blue";
  }
}

export function applyAccent(accent: Accent): void {
  const root = document.documentElement;
  if (accent === "blue") delete root.dataset.accent;
  else root.dataset.accent = accent;
}

export function saveAccent(accent: Accent): void {
  try {
    if (accent === "blue") window.localStorage.removeItem(ACCENT_STORAGE_KEY);
    else window.localStorage.setItem(ACCENT_STORAGE_KEY, accent);
  } catch {
    // Storage unavailable: the accent still applies for this session.
  }
}
