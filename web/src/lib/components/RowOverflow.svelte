<script lang="ts">
  /**
   * The second half of "one primary action per row".
   *
   * A rule that says "at most one visible action" is only half a design; the
   * other half is where the rest go. Without a shared answer each surface
   * invents one, and the page ends up with three different overflow idioms —
   * which is how the provider cards came to carry Test, Details, Select models…
   * and Select side by side in the first place. Four controls repeated down a
   * list of providers is not four controls, it is four times however many
   * providers, and the owner reads all of them to find the one they want.
   *
   * Deliberately small: a trigger, a menu, dismissal, and nothing else. It does
   * not own the actions, their labels or their order — the row does, because
   * only the row knows which of them is the primary one that should *not* be in
   * here.
   */
  import { leaveSurface } from "../dialogMotion";
  import { tick } from "svelte";
  import { menuItems, menuKeys } from "../menuKeys";
  import Icon from "./Icon.svelte";

  export interface OverflowItem {
    label: string;
    run: () => void;
    disabled?: boolean;
  }

  let {
    items,
    /** Names the row in the trigger's accessible name. */
    label,
  }: {
    items: OverflowItem[];
    label: string;
  } = $props();

  let open = $state(false);
  let root = $state<HTMLDivElement>();
  let trigger = $state<HTMLButtonElement>();
  let menu = $state<HTMLDivElement>();

  /**
   * Which edge the menu hangs from.
   *
   * `end` — the menu's right edge on the trigger's — is right for a row whose
   * actions sit at the far right, which is most of them. It is wrong for a
   * trigger near the left of the page: the menu then reaches leftwards past the
   * content column, and the shell's content area is a scroller, so the part
   * that spills is *clipped* rather than merely overlapping. Found on the
   * Models provider cards, where the first card's overflow opened with its left
   * third cut off and the visible remainder was not where a pointer expected it.
   *
   * Measured rather than declared by the call site: whether a menu fits is a
   * fact about this viewport at this scroll position, and a prop would be the
   * author guessing about both.
   */
  let align = $state<"start" | "end">("end");

  function choose(item: OverflowItem) {
    if (item.disabled) return;
    open = false;
    // Focus goes back to the trigger first: a dialog the item opens records
    // the focused element to return to, and the menu item is about to go.
    trigger?.focus();
    item.run();
  }

  /**
   * Where the menu sits, in viewport pixels. Fixed, not absolute: a list that
   * rounds its corners with `overflow: hidden` (Projects, 2026-12-05) cut the
   * menu off below its row, leaving one half-visible item. Measured from the
   * trigger on every open, flipped above it when the space below is short.
   */
  let place = $state<{ top: number; left: number } | null>(null);

  $effect(() => {
    if (!open || menu === undefined || trigger === undefined) return;
    // Re-measure on every open: the row may have scrolled since the last one.
    const anchor = trigger.getBoundingClientRect();
    // Its layout size: the entrance scales what is drawn, not what is laid out.
    const box = { width: menu.offsetWidth, height: menu.offsetHeight };
    // The edge that clips it: a dialog the row sits in, or the page.
    const limit =
      root?.closest<HTMLElement>('[role="dialog"], .content')?.getBoundingClientRect().left ?? 0;
    align = anchor.right - box.width < limit + 8 ? "start" : "end";
    const left = align === "end" ? anchor.right - box.width : anchor.left;
    const below = anchor.bottom + 4;
    // The top bar is drawn over the page, so a menu behind it is out of sight.
    const bar = root?.closest("main") ? document.querySelector("header.topbar") : null;
    const floor = Math.max(0, bar?.getBoundingClientRect().bottom ?? 0) + 8;
    const last = window.innerHeight - 8 - box.height;
    const above = anchor.top - box.height - 4;
    // Room on neither side, as on a phone held sideways: over its own button.
    const top = below <= last ? below : above >= floor ? above : Math.max(floor, last);
    place = { top, left: Math.max(8, left) };
    // A fixed menu would stay put while its row scrolls away: close instead.
    // Only when the row moved: the browser reports a scroll a frame late, and
    // one that ended before the menu opened used to close it at once.
    const button = trigger;
    const close = () => (open = false);
    const onScroll = () => {
      const now = button.getBoundingClientRect();
      if (Math.abs(now.top - anchor.top) > 1 || Math.abs(now.left - anchor.left) > 1) close();
    };
    window.addEventListener("scroll", onScroll, true);
    window.addEventListener("resize", close);
    return () => {
      window.removeEventListener("scroll", onScroll, true);
      window.removeEventListener("resize", close);
      place = null;
    };
  });

  /**
   * A `role="menu"` promises menu keys: opening moves focus to the first item,
   * the arrow keys, Home and End move between items (`menuKeys`), and Tab
   * leaves the menu closed. Found in the 2026-12-14 audit of the Projects row
   * menu, where focus stayed on the trigger and the arrows did nothing. First
   * focus waits for placement here: the menu is hidden until it has a place.
   */
  const enabledItems = () => (menu === undefined ? [] : menuItems(menu));

  // After placement: the menu is `visibility: hidden` until it has a place,
  // and a browser will not focus a hidden element.
  let focusedOnOpen = false;
  $effect(() => {
    if (!open) { focusedOnOpen = false; return; }
    if (place === null || menu === undefined || focusedOnOpen) return;
    focusedOnOpen = true;
    // tick: the style that lifts `visibility: hidden` lands with this update.
    void tick().then(() => { if (open) enabledItems()[0]?.focus(); });
  });

  // Arrows, Home and End come from the shared `menuKeys`; Tab leaves this
  // menu closed, which a menu that stays open on Tab does not want.
  function onMenuKey(event: KeyboardEvent) {
    if (event.key === "Tab") open = false;
  }

  $effect(() => {
    if (!open) return;
    const onPointerDown = (event: PointerEvent) => {
      if (root !== undefined && !root.contains(event.target as Node)) open = false;
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      event.preventDefault();
      event.stopImmediatePropagation();
      open = false;
      trigger?.focus();
    };
    window.addEventListener("pointerdown", onPointerDown);
    window.addEventListener("keydown", onKey, true);
    return () => {
      window.removeEventListener("pointerdown", onPointerDown);
      window.removeEventListener("keydown", onKey, true);
    };
  });
</script>

{#if items.length > 0}
  <div class="overflow" bind:this={root}>
    <button
      type="button"
      class="btn btn-ghost btn-sm overflow-trigger"
      aria-haspopup="menu"
      aria-expanded={open}
      aria-label={`More actions for ${label}`}
      bind:this={trigger}
      onclick={() => (open = !open)}
    ><Icon name="more" size="sm" /></button>

    {#if open}
      <div
        class="overflow-menu menu-surface" out:leaveSurface
        data-align={align}
        style:top={place ? `${place.top}px` : undefined}
        style:left={place ? `${place.left}px` : undefined}
        style:--menu-origin={place && trigger && place.top < trigger.getBoundingClientRect().top ? (align === "end" ? "bottom right" : "bottom left") : align === "end" ? "top right" : "top left"}
        style:visibility={place ? undefined : "hidden"}
        role="menu"
        aria-label={`${label} actions`}
        tabindex="-1"
        bind:this={menu}
        use:menuKeys
        onkeydown={onMenuKey}
      >
        {#each items as item (item.label)}
          <button
            type="button"
            role="menuitem"
            class="menu-item"
            tabindex="-1"
            disabled={item.disabled}
            onclick={() => choose(item)}
          >{item.label}</button>
        {/each}
      </div>
    {/if}
  </div>
{/if}

<style>
  .overflow {
    position: relative;
    display: inline-flex;
  }
  .overflow-trigger {
    padding: 0.25rem 0.4rem;
  }
  .overflow-menu {
    position: fixed;
    z-index: var(--z-popover);
    width: max-content;
    min-width: 12rem;
    display: grid;
    gap: 1px;
    padding: 0.25rem;
    text-align: left;
  }
</style>
