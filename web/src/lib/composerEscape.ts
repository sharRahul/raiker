/**
 * Escape in the composer, when no menu or dialog has claimed it.
 *
 * - While a turn runs and nothing is typed, Escape stops the turn — the same
 *   as the Stop button, without reaching for the mouse.
 * - With a draft, a second Escape within `DOUBLE_MS` clears it. The clear goes
 *   through the editing command so the browser's own undo (Ctrl+Z) brings the
 *   draft back; a programmatic assignment would leave nothing to undo.
 *
 * Returns what it did, so a view can say so or test it.
 */
export const DOUBLE_MS = 600;

let lastEscape = 0;

export type EscapeOutcome = "stop" | "armed" | "cleared" | "none";

export function composerEscape(options: {
  input: HTMLTextAreaElement | null | undefined;
  draft: string;
  running: boolean;
  stop: () => void;
  clear: () => void;
  now?: number;
}): EscapeOutcome {
  const now = options.now ?? Date.now();
  if (options.draft.trim() === "") {
    lastEscape = 0;
    if (!options.running) return "none";
    options.stop();
    return "stop";
  }
  if (now - lastEscape > DOUBLE_MS) {
    lastEscape = now;
    return "armed";
  }
  lastEscape = 0;
  const input = options.input;
  let undoable = false;
  if (input && typeof document !== "undefined" && typeof document.execCommand === "function") {
    input.focus();
    input.select();
    try {
      undoable = document.execCommand("delete");
    } catch {
      undoable = false;
    }
  }
  if (!undoable || (input && input.value !== "")) options.clear();
  return "cleared";
}
