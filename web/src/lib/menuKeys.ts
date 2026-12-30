/**
 * Menu keys for any `role="menu"` element (Svelte action: `use:menuKeys`).
 *
 * A menu role promises keyboard behaviour that a plain list of buttons lacks:
 * opening moves focus into the menu (to the checked choice of a radio menu,
 * otherwise the first item), the arrow keys move between items and wrap,
 * and Home and End jump to the ends. Closing stays with each menu; one that
 * had no Escape passes `onEscape`, which closes it and refocuses its trigger.
 * Found in the 2026-12-14 audit of row, composer and context menus
 * (FIXED-1667, FIXED-1668).
 */
import { tick } from "svelte";

const ITEM = '[role="menuitem"], [role="menuitemradio"], [role="menuitemcheckbox"]';

export function menuItems(menu: HTMLElement): HTMLElement[] {
  return [...menu.querySelectorAll<HTMLElement>(ITEM)].filter(
    (item) => !(item as HTMLButtonElement).disabled && item.getAttribute("aria-disabled") !== "true",
  );
}

export function menuKeys(menu: HTMLElement, options: { onEscape?: () => void } = {}) {
  // What had focus when the menu opened: restored after Escape when the
  // menu's own close left focus nowhere (the menu is gone, or on the body).
  // HTML or SVG: a Memory map node is an SVG `<g>`.
  const active = document.activeElement;
  const opener = active instanceof HTMLElement || active instanceof SVGElement ? active : null;

  function first(): HTMLElement | undefined {
    const items = menuItems(menu);
    return items.find((item) => item.getAttribute("aria-checked") === "true") ?? items[0];
  }

  function onKey(event: KeyboardEvent) {
    if (event.key === "Escape" && options.onEscape) {
      event.preventDefault();
      event.stopPropagation();
      options.onEscape();
      void tick().then(() => {
        const lost = document.activeElement === null || document.activeElement === document.body || menu.contains(document.activeElement);
        if (lost && opener?.isConnected && opener !== document.body) opener.focus();
      });
      return;
    }
    const items = menuItems(menu);
    if (items.length === 0) return;
    const at = items.indexOf(document.activeElement as HTMLElement);
    let next: number | null = null;
    if (event.key === "ArrowDown") next = at < 0 ? 0 : (at + 1) % items.length;
    else if (event.key === "ArrowUp") next = at < 0 ? items.length - 1 : (at - 1 + items.length) % items.length;
    else if (event.key === "Home") next = 0;
    else if (event.key === "End") next = items.length - 1;
    if (next === null) return;
    event.preventDefault();
    items[next].focus();
  }

  menu.addEventListener("keydown", onKey);
  // After the update that shows the menu: a hidden element cannot take focus.
  void tick().then(() => {
    if (!menu.isConnected || menu.contains(document.activeElement)) return;
    first()?.focus();
    if (menu.contains(document.activeElement)) return;
    // A menu with nothing to choose yet (no model connected) still takes focus,
    // so Escape and a screen reader start from it.
    requestAnimationFrame(() => (first() ?? menu).focus());
  });
  return {
    destroy() {
      menu.removeEventListener("keydown", onKey);
    },
  };
}
