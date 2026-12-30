/** Unsent text is kept per workspace and project for this browser session only.
 * Attachments and execution/model settings remain owned by their surfaces. */
// This registry's membership is deliberately not reactive: callers react to the
// `$state` draft values. Making the Map reactive mutates state when a draft is
// first resolved from a `$derived`, which Svelte correctly refuses.
// eslint-disable-next-line svelte/prefer-svelte-reactivity
const drafts = new Map<string, { text: string }>();
export function workDraft(projectId: string, surface: "chat" | "build" | "design"): { text: string } {
  const key = JSON.stringify([surface, projectId]);
  const existing = drafts.get(key);
  if (existing) return existing;
  const draft = $state({ text: "" });
  drafts.set(key, draft);
  return draft;
}

/**
 * Take an unsent message along when its project is chosen from its own composer.
 * The picker there says where *this* message goes; without this, choosing a
 * project emptied the box. Text already waiting in the other project stays, and
 * so does this one: neither overwrites the other.
 */
export function carryWorkDraft(from: string, to: string, surface: "chat" | "build" | "design"): void {
  if (from === to) return;
  const source = workDraft(from, surface);
  const target = workDraft(to, surface);
  if (source.text === "" || target.text !== "") return;
  target.text = source.text;
  source.text = "";
}

/** Clear browser-session drafts when the owning session/test boundary ends. */
export function resetWorkDrafts(): void {
  drafts.clear();
}
