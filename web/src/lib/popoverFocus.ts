/**
 * Focus for a non-modal pop-up that is not a `role="menu"` (Svelte action:
 * `use:popoverFocus`). Opening one moves focus to its current choice, otherwise
 * to the panel itself, so the keyboard and a screen reader arrive where the eye
 * does. Tab then continues inside it. Closing stays with each pop-up.
 */
import { tick } from "svelte";

const CURRENT = '[aria-checked="true"], [aria-pressed="true"]';

export function popoverFocus(panel: HTMLElement) {
  if (!panel.hasAttribute("tabindex")) panel.tabIndex = -1;
  void tick().then(() => {
    if (!panel.isConnected || panel.contains(document.activeElement)) return;
    const current = panel.querySelector<HTMLElement>(CURRENT);
    (current !== null && !(current as HTMLButtonElement).disabled ? current : panel).focus({ preventScroll: true });
  });
}
