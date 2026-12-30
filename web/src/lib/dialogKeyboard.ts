import { onDialogLeave, returnFocusTo } from "./dialogMotion";

/** Keyboard behavior for custom dialogs that share the shell's overlay stack. */
export function dialogKeyboard(node: HTMLElement, dismiss: () => void) {
  const opener = document.activeElement;
  let active = true;
  const release = onDialogLeave(node, () => {
    active = false;
    document.removeEventListener("focusin", keepFocus);
    document.removeEventListener("keydown", keydown, true);
    returnFocusTo(opener, node);
  });
  const controls = () => [...node.querySelectorAll<HTMLElement>(
    'button, input, select, textarea, a[href], [tabindex]',
  )].filter(element => element.tabIndex >= 0 && !element.matches(":disabled")
    && !element.closest("[hidden], [inert]") && element.getClientRects().length > 0);
  queueMicrotask(() => {
    if (active) (controls().find(element => element.matches("input, select, textarea")) ?? node).focus();
  });
  function isTopmost() {
    if (document.querySelector("dialog[open]")) return false;
    const dialogs = [...document.querySelectorAll('[role="dialog"][aria-modal="true"]')];
    return dialogs.filter(dialog => !dialog.closest("[hidden], [inert]")
      && getComputedStyle(dialog).display !== "none"
      && getComputedStyle(dialog).visibility !== "hidden").at(-1) === node;
  }
  function keepFocus(event: FocusEvent) {
    if (isTopmost() && !node.contains(event.target as Node)) node.focus();
  }
  function keydown(event: KeyboardEvent) {
    if (!isTopmost() || event.isComposing) return;
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopImmediatePropagation();
      dismiss();
    }
    if (event.key !== "Tab") return;
    const items = controls();
    const boundary = event.shiftKey ? items[0] : items.at(-1);
    if (items.includes(document.activeElement as HTMLElement) && document.activeElement !== boundary) return;
    event.preventDefault();
    (event.shiftKey ? items.at(-1) ?? node : items[0] ?? node).focus();
  }
  document.addEventListener("focusin", keepFocus);
  document.addEventListener("keydown", keydown, true);
  return {
    destroy() {
      release();
    },
  };
}
