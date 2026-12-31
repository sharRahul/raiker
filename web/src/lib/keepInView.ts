/**
 * Keep the current item of a menu in sight (Svelte action:
 * `use:keepInView={current}`). On a phone these menus are one row that swipes;
 * opened on a later section, the row showed only the first few names. It moves
 * the row sideways and never the page.
 */
import { tick } from "svelte";

/** Where to scroll a row so an item sits in its middle, within what it has. */
export function centred(itemLeft: number, itemWidth: number, rowWidth: number, scrollWidth: number): number {
  return Math.max(0, Math.min(itemLeft - (rowWidth - itemWidth) / 2, scrollWidth - rowWidth));
}

export function keepInView(row: HTMLElement, current: unknown) {
  void current; // only its change matters: Svelte calls `update` for it
  async function show() {
    await tick();
    const item = row.querySelector<HTMLElement>('[aria-current]:not([aria-current="false"])');
    if (item === null || row.scrollWidth <= row.clientWidth) return;
    const left = item.getBoundingClientRect().left - row.getBoundingClientRect().left + row.scrollLeft;
    row.scrollLeft = centred(left, item.offsetWidth, row.clientWidth, row.scrollWidth);
  }
  void show();
  return { update: () => void show() };
}
