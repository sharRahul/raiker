/**
 * Single-letter keys for a review area (Svelte action: `use:reviewKeys`).
 *
 * Bound to the area rather than to the page, so a letter typed anywhere else
 * decides nothing. Inside it, a key typed into a field is text, a held key
 * decides once, and a browser or system shortcut is left alone.
 */
export interface ReviewKeyOptions {
  /** Handle one key; true when it was used. Letters arrive in lower case. */
  onkey: (key: string) => boolean;
  /** A field is open: only Escape is offered, and it is offered from the field. */
  typing: boolean;
}

function takesText(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  if (target.isContentEditable || target.matches("textarea, select, [contenteditable='true'], [role='textbox']")) return true;
  return target instanceof HTMLInputElement && !["checkbox", "radio", "button"].includes(target.type);
}

export function reviewKeys(area: HTMLElement, options: ReviewKeyOptions) {
  let current = options;
  function onKeydown(event: KeyboardEvent) {
    if (event.defaultPrevented || event.repeat || event.isComposing) return;
    if (event.ctrlKey || event.metaKey || event.altKey) return;
    if (event.key === "Escape" ? !current.typing : takesText(event.target)) return;
    if (current.onkey(event.key.length === 1 ? event.key.toLowerCase() : event.key)) event.preventDefault();
  }
  area.addEventListener("keydown", onKeydown);
  return {
    update(next: ReviewKeyOptions) { current = next; },
    destroy() { area.removeEventListener("keydown", onKeydown); },
  };
}
