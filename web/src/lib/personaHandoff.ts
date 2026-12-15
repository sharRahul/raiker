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

let pending: string | null = null;

/** Ask the next Personas mount to open its form with these instructions. */
export function requestPersonaDraft(instructions: string): void {
  pending = instructions.trim().slice(0, PERSONA_INSTRUCTIONS_MAX);
}

/** Take the waiting instructions, if any. Reading them clears them. */
export function takePersonaDraft(): string | null {
  const draft = pending;
  pending = null;
  return draft;
}
