/**
 * ADR-0005 §3 — **Save as persona** on a Chat turn.
 *
 * The turn's request becomes a persona's instructions in Settings ›
 * Personalisation › Personas. Settings mounts only when its route is entered,
 * so the draft waits here as a one-shot request the next Personas mount takes
 * (the pattern `goalHandoff.ts` uses for Goals).
 *
 * It carries text, not authority: nothing is created until the owner saves the
 * form, and a saved persona can only narrow a turn.
 */
/** The form's own limit; a longer request is cut rather than refused. */
export const PERSONA_INSTRUCTIONS_MAX = 4000;

/** What the form opens filled with. Text only unless a starter gave the rest. */
export interface PersonaDraft {
  name?: string;
  description?: string;
  instructions: string;
  /** The tool families it keeps; left out, it follows the turn. */
  tool_ceiling?: readonly string[];
}

let pending: PersonaDraft | null = null;

/** Ask the next Personas mount to open its form with this draft. */
export function requestPersonaDraft(draft: string | PersonaDraft): void {
  const given = typeof draft === "string" ? { instructions: draft } : draft;
  pending = { ...given, instructions: given.instructions.trim().slice(0, PERSONA_INSTRUCTIONS_MAX) };
}

/** Take the waiting draft, if any. Reading it clears it. */
export function takePersonaDraft(): PersonaDraft | null {
  const draft = pending;
  pending = null;
  return draft;
}
