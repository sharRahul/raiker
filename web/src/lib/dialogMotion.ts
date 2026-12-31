/**
 * How dialogs, their scrims and menus leave the screen.
 *
 * They arrive with CSS (`app.css`, "Dialogs"). Leaving needs the element to
 * stay a moment longer than the state that drew it, which is what these Svelte
 * `out:` functions do. Three rules hold for all of them:
 *
 * - The page is usable at once. A closing surface is inert, focus goes back to
 *   its opener when it starts to leave, and only the picture lingers.
 * - It leaves the way it came, faster, and with reduced motion it only fades.
 * - The next press or key ends the fade first. Svelte reuses an element that is
 *   still leaving, so a dialog reopened within the fade came back closed and
 *   unseen, still holding what was typed in it. Ended first, it starts afresh.
 */
import { cubicOut } from "svelte/easing";

/** Matches `--motion-exit` in app.css. */
const EXIT_MS = 120;

/** What a dialog must hand back (focus, the page behind it) when it closes. */
const releases = new WeakMap<Element, () => void>();

/** Register what closing this dialog gives back. It runs once, whichever comes first. */
export function onDialogLeave(node: Element, release: () => void): () => void {
  let done = false;
  const once = () => {
    if (done) return;
    done = true;
    releases.delete(node);
    release();
  };
  releases.set(node, once);
  return once;
}

/**
 * Give focus back to the opener, unless something else has taken it since. A
 * dialog that opens another, or a page that moves on, keeps the focus it set.
 */
export function returnFocusTo(opener: Element | null, from: Element | null | undefined): void {
  if (!(opener instanceof HTMLElement) || !opener.isConnected) return;
  const active = document.activeElement;
  if (active !== null && active !== document.body && !(from?.contains(active) ?? false)) return;
  opener.focus({ preventScroll: true });
}

function duration(node: Element): number {
  // jsdom has no animations: there the element goes at once.
  return typeof node.animate === "function" ? EXIT_MS : 0;
}

const leaving = new Set<Element>();
const INPUTS = ["pointerdown", "keydown", "click"] as const;

/** Finish every exit now, so each element is gone before the input reaches the page. */
function endFades() {
  for (const type of INPUTS) window.removeEventListener(type, endFades, true);
  const nodes = [...leaving];
  leaving.clear();
  for (const node of nodes) {
    // Svelte draws an exit as two animations, one after the other, and goes on
    // from each one's `onfinish`. The browser would only send that next frame.
    for (let step = 0; step < 2 && node.isConnected; step += 1) {
      for (const animation of node.getAnimations()) {
        animation.onfinish?.call(animation, new Event("finish") as AnimationPlaybackEvent);
      }
    }
  }
}

function endsWithNextInput(node: Element) {
  if (duration(node) === 0) return;
  leaving.add(node);
  for (const type of INPUTS) window.addEventListener(type, endFades, true);
  setTimeout(() => {
    leaving.delete(node);
    if (leaving.size === 0) for (const type of INPUTS) window.removeEventListener(type, endFades, true);
  }, EXIT_MS * 2);
}

/**
 * A native `<dialog>`. Closing it here hands the page and focus back at once;
 * the browser draws the fade (`dialog.modal-card` in app.css) on the closed
 * element until Svelte removes it.
 */
export function leaveDialog(node: HTMLDialogElement) {
  if (node.open) {
    if (typeof node.close === "function") node.close();
    else node.removeAttribute("open");
  }
  releases.get(node)?.();
  endsWithNextInput(node);
  return { duration: duration(node) };
}

/** A scrim with a dialog inside it, or a menu or pop-up on its own. */
export function leaveSurface(node: Element) {
  for (const dialog of [node, ...node.querySelectorAll('[role="dialog"]')]) releases.get(dialog)?.();
  endsWithNextInput(node);
  return { duration: duration(node), easing: cubicOut, css: (t: number) => `opacity:${t}` };
}
