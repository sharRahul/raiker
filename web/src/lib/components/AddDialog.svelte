<script lang="ts">
  /**
   * QUI-L04 — layout D, the Add dialog.
   *
   * A page shows what you have; adding something new happens here. A 640 px
   * centred dialog: search, categories, one card per option, then the chosen
   * option's steps. Choosing a source comes first, and the later steps show
   * only that source, never the whole catalogue beside them.
   *
   * Rendered only while open (`{#if adding}<AddDialog … />{/if}`): it takes
   * focus on mount and gives it back to whatever opened it on close.
   *
   * Not a native `<dialog>` opened with `showModal()`. That puts it in the
   * browser's top layer, above every z-index, and a step inside it opens
   * windows of its own — a provider's sign-in, its model list, a GitHub device
   * code — which then drew *underneath* it and could not be used. It sits at
   * `--z-panel`, below the scrim layer those windows use.
   */
  import { leaveSurface, onDialogLeave, returnFocusTo } from "../dialogMotion";
  import { onMount, untrack, type Snippet } from "svelte";
  import Icon from "./Icon.svelte";
  import type { AddOption } from "../addDialog";


  let {
    title,
    options,
    chosen = $bindable(null),
    searchLabel = "Search",
    startCategory = "All",
    onclose,
    card,
    mark,
    steps,
  }: {
    title: string;
    options: AddOption[];
    chosen?: string | null;
    searchLabel?: string;
    /** The category shown first, for a link that named one. */
    startCategory?: string;
    onclose: () => void;
    /** Optional richer card body; the name, description and note otherwise. */
    card?: Snippet<[AddOption]>;
    /** The option's own logo, before its name. The name says who it is. */
    mark?: Snippet<[AddOption]>;
    /** The chosen option's steps. */
    steps: Snippet<[AddOption]>;
  } = $props();

  let dialogElement = $state<HTMLDivElement>();
  let query = $state("");
  let category = $state(untrack(() => startCategory));

  const categories = $derived(["All", ...new Set(options.map((option) => option.category))]);
  const visible = $derived(
    options.filter((option) => {
      const words = query.trim().toLowerCase();
      return (
        (category === "All" || option.category === category) &&
        (words === "" ||
          `${option.name} ${option.description} ${option.category}`.toLowerCase().includes(words))
      );
    }),
  );
  const chosenOption = $derived(options.find((option) => option.id === chosen) ?? null);

  const byTouch = () => typeof window.matchMedia === "function" && window.matchMedia("(pointer: coarse)").matches === true;

  // Each source is a new short task. Preserve form state, but start its view
  // at the heading instead of inheriting another source's scroll position.
  $effect(() => {
    const selected = chosen;
    const element = dialogElement;
    if (!element) return;
    queueMicrotask(() => {
      element.scrollTop = 0;
      // A step with one field to fill starts in it. The list starts in its
      // search, except on a touch screen, where that raises a keyboard over it.
      const start = selected !== null ? "[data-autofocus]" : byTouch() ? "header button" : 'input[type="search"]';
      (element.querySelector<HTMLElement>(start)
        ?? element.querySelector<HTMLElement>("header button"))?.focus({ preventScroll: true });
    });
  });

  onMount(() => {
    const returnFocus =
      document.activeElement instanceof HTMLElement ? document.activeElement : null;
    dialogElement?.querySelector<HTMLElement>(byTouch() ? "button" : "input, button")?.focus();
    const modalSelector = '[role="dialog"][aria-modal="true"], dialog[open]';
    const node = dialogElement;
    const modals = () => Array.from(document.querySelectorAll<HTMLElement>(modalSelector))
      .filter((element) => !element.closest("[hidden]") && getComputedStyle(element).display !== "none");
    const ownsKeyboard = () => {
      const opened = modals();
      return (opened.filter((element) => element.matches("dialog[open]")).at(-1) ?? opened.at(-1)) === dialogElement;
    };
    const focusables = () => Array.from(dialogElement?.querySelectorAll<HTMLElement>(
      'a[href], button:not(:disabled), input:not(:disabled), select:not(:disabled), textarea:not(:disabled), summary, [tabindex]:not([tabindex="-1"])',
    ) ?? []).filter((element) => !element.closest('[hidden], [inert]')
      && getComputedStyle(element).display !== "none" && getComputedStyle(element).visibility !== "hidden"
      // Browsers have layout; jsdom does not. Exclude controls inside closed
      // disclosures and hidden ancestors from the real keyboard boundary.
      && (document.documentElement.getClientRects().length === 0 || element.getClientRects().length > 0));

    // Inert the branches outside every open modal. A provider may open a
    // sibling dialog (or a native top-layer dialog), so its ancestor path
    // must stay available while the rest of the app remains inert.
    const background = new Map<HTMLElement, boolean>();
    const restoreBackground = () => {
      for (const [element, inert] of background) element.inert = inert;
      background.clear();
    };
    const updateBackground = () => {
      restoreBackground();
      const opened = modals();
      const visit = (element: HTMLElement) => {
        if (opened.includes(element)) return;
        if (opened.some((modal) => element.contains(modal))) {
          for (const child of element.children) if (child instanceof HTMLElement) visit(child);
        } else {
          background.set(element, Boolean(element.inert));
          element.inert = true;
        }
      };
      for (const child of document.body.children) if (child instanceof HTMLElement) visit(child);
    };
    updateBackground();
    const observer = new MutationObserver(updateBackground);
    observer.observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ["open", "aria-modal"] });
    const onFocus = (event: FocusEvent) => {
      if (ownsKeyboard() && !dialogElement?.contains(event.target as Node)) {
        (focusables()[0] ?? dialogElement)?.focus();
      }
    };
    const onKeydown = (event: KeyboardEvent) => {
      if (event.defaultPrevented || !ownsKeyboard()) return;
      if (event.key === "Tab") {
        const items = focusables();
        const first = items[0];
        const last = items.at(-1);
        if (items.length === 0 || (event.shiftKey ? document.activeElement === first : document.activeElement === last)
          || !dialogElement?.contains(document.activeElement)) {
          event.preventDefault();
          (event.shiftKey ? last : first)?.focus();
          if (items.length === 0) dialogElement?.focus();
        }
        return;
      }
      if (event.key !== "Escape" || event.defaultPrevented) return;
      event.preventDefault();
      if (chosen !== null) chosen = null;
      else onclose();
    };
    window.addEventListener("keydown", onKeydown);
    document.addEventListener("focusin", onFocus);
    const release = () => {
      observer.disconnect();
      restoreBackground();
      window.removeEventListener("keydown", onKeydown);
      document.removeEventListener("focusin", onFocus);
      returnFocusTo(returnFocus, node);
    };
    return node ? onDialogLeave(node, release) : release;
  });

  function backdrop(event: MouseEvent) {
    if (event.target === event.currentTarget) onclose();
  }
</script>

<div class="add-backdrop modal-scrim" out:leaveSurface role="presentation" onclick={backdrop}>
<div
  class="add-dialog modal-card"
  role="dialog"
  aria-modal="true"
  tabindex="-1"
  bind:this={dialogElement}
  aria-label={title}
>
  <header>
    {#if chosenOption !== null}
      <button type="button" class="btn btn-ghost btn-sm" onclick={() => (chosen = null)}>
        <Icon name="chevron-left" size="sm" /> Back
      </button>
    {/if}
    <h2 id="add-dialog-title">{chosenOption?.name ?? title}</h2>
    <button type="button" class="btn btn-ghost btn-sm close" aria-label="Close" onclick={onclose}>
      <Icon name="x" size="sm" />
    </button>
  </header>

  {#if chosenOption === null}
    <label class="add-search">
      <Icon name="search" size="sm" />
      <span class="sr-only">{searchLabel}</span>
      <input type="search" bind:value={query} placeholder={searchLabel} />
    </label>
    {#if categories.length > 2}
      <div class="chip-row" role="group" aria-label="Categories">
        {#each categories as item (item)}
          <button
            type="button"
            class="chip"
            aria-pressed={category === item}
            onclick={() => (category = item)}>{item}</button
          >
        {/each}
      </div>
    {/if}
    <ul class="add-options" aria-label="Options">
      {#each visible as option (option.id)}
        <li>
          <button
            type="button"
            class="add-option"
            disabled={option.disabled}
            onclick={() => (chosen = option.id)}
          >
            {#if card}
              {@render card(option)}
            {:else}
              <span class="option-name">
                {#if mark}<span class="option-mark" aria-hidden="true">{@render mark(option)}</span>{/if}{option.name}
                {#if option.note}<small>{option.note}</small>{/if}
              </span>
              <span class="option-description">{option.description}</span>
            {/if}
          </button>
        </li>
      {:else}
        <li class="no-match">Nothing matches “{query}”.</li>
      {/each}
    </ul>
  {:else}
    <div class="add-steps">
      {@render steps(chosenOption)}
    </div>
  {/if}
</div>
</div>

<style>
  .add-backdrop {
    position: fixed;
    inset: 0;
    z-index: var(--z-panel);
    display: grid;
    place-items: center;
    padding: var(--space-4);
    background: var(--overlay);
  }
  .add-dialog {
    color: var(--text-1);
    width: min(640px, calc(100vw - 2rem));
    max-height: min(85vh, 52rem);
    overflow-y: auto;
    padding: var(--space-5);
    border: 1px solid var(--border);
    border-radius: var(--r-lg);
    background: var(--dialog-bg);
    box-shadow: var(--shadow-2);
  }
  header {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    margin-bottom: var(--space-3);
  }
  header h2 {
    flex: 1;
    margin: 0;
    font-size: var(--text-lg);
  }
  .add-search {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    padding: 0 var(--space-3);
    min-height: var(--control-normal);
    border: 1px solid var(--border-strong);
    border-radius: var(--r-sm);
    background: var(--surface);
    color: var(--text-3);
  }
  /* The frame is the field: focus marks the frame, not a second box inside it. */
  .add-search:focus-within {
    outline: 2px solid var(--focus-ring);
    outline-offset: 1px;
  }
  .add-search input,
  .add-search input:focus-visible {
    box-shadow: none;
    min-height: 0;
    padding: 0;
  }
  .add-search input {
    flex: 1;
    min-width: 0;
    border: 0;
    outline: 0;
    background: transparent;
    color: var(--text-1);
    font: inherit;
  }
  .chip-row {
    margin-top: var(--space-3);
  }
  .add-options {
    list-style: none;
    margin: var(--space-3) 0 0;
    padding: 0;
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: var(--space-2);
  }
  .add-option {
    display: grid;
    gap: 0.2rem;
    width: 100%;
    min-height: 72px;
    padding: var(--space-3);
    border: 1px solid var(--border);
    border-radius: var(--r-md);
    background: var(--surface);
    color: inherit;
    text-align: left;
    cursor: pointer;
  }
  .add-option:hover:not(:disabled) {
    background: var(--sunken);
    border-color: var(--border-strong);
  }
  .add-option:disabled {
    cursor: not-allowed;
    opacity: 0.7;
  }
  .option-name {
    font-weight: 650;
  }
  .option-mark {
    display: inline-flex;
    margin-right: var(--space-2);
    vertical-align: middle;
  }
  .option-name small {
    margin-left: var(--space-2);
    color: var(--text-3);
    font-size: var(--text-xs);
    font-weight: 550;
  }
  .option-description {
    color: var(--text-2);
    font-size: var(--text-sm);
  }
  .no-match {
    grid-column: 1 / -1;
    padding: var(--space-4);
    color: var(--text-3);
    text-align: center;
  }
  .add-steps {
    display: grid;
    gap: var(--space-3);
  }
</style>
