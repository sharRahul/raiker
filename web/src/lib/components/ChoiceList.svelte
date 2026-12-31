<script lang="ts" module>
  export interface Choice {
    id: string;
    label: string;
    /** Shown in the code face at the end of the label: the exact words a choice covers. */
    code?: string;
    detail?: string;
    tag?: string;
    /** A letter that also picks this one, for people who learned it. */
    letter?: string;
  }
</script>

<script lang="ts">
  /**
   * One numbered list of choices, the same wherever Raiker waits for the owner:
   * a question, an approval, a plan, a connected server's request.
   *
   * The number on each row is also its key, and Up and Down move between rows,
   * but only while focus is already in the list: a key pressed in the composer
   * or on another card never decides anything here. The list never takes focus
   * for itself and nothing starts out picked.
   */
  let {
    choices,
    label,
    disabled = false,
    multiple = false,
    picked = [],
    onpick,
  }: {
    choices: Choice[];
    /** What is being chosen, for a screen reader. */
    label: string;
    disabled?: boolean;
    /** Rows switch on and off instead of deciding at once. */
    multiple?: boolean;
    picked?: readonly string[];
    onpick: (id: string) => void;
  } = $props();

  let list = $state<HTMLDivElement | null>(null);

  function onkeydown(event: KeyboardEvent) {
    if (disabled || event.altKey || event.ctrlKey || event.metaKey || event.repeat && /^[0-9a-z]$/i.test(event.key)) return;
    const rows = Array.from(list?.querySelectorAll<HTMLButtonElement>("button.choice") ?? []);
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      const at = rows.indexOf(document.activeElement as HTMLButtonElement);
      const step = event.key === "ArrowDown" ? 1 : -1;
      event.preventDefault();
      rows[(at + step + rows.length) % rows.length]?.focus();
      return;
    }
    if (event.shiftKey) return;
    const key = event.key.toLowerCase();
    const choice = /^[1-9]$/.test(key) ? choices[Number(key) - 1] : choices.find((item) => item.letter?.toLowerCase() === key);
    if (choice === undefined) return;
    event.preventDefault();
    event.stopPropagation();
    onpick(choice.id);
  }
</script>

<!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
<div class="choices" role="group" aria-label={label} bind:this={list} {onkeydown}>
  {#each choices as choice, index (choice.id)}
    <button
      type="button"
      class="choice"
      class:picked={picked.includes(choice.id)}
      role={multiple ? "checkbox" : undefined}
      aria-checked={multiple ? picked.includes(choice.id) : undefined}
      aria-pressed={!multiple && picked.includes(choice.id) ? true : undefined}
      aria-keyshortcuts={index < 9 ? String(index + 1) : undefined}
      {disabled}
      onclick={() => onpick(choice.id)}
    >
      <span class="number" aria-hidden="true">{multiple && picked.includes(choice.id) ? "✓" : index + 1}</span>
      <span class="words">
        <span class="label">{choice.label} {#if choice.code}<code>{choice.code}</code>{/if} {#if choice.tag}<span class="tag">{choice.tag}</span>{/if}</span>
        {#if choice.detail}<span class="detail">{choice.detail}</span>{/if}
      </span>
    </button>
  {/each}
</div>

<style>
  .choices { display: grid; gap: var(--space-1); }
  .choice {
    display: grid;
    grid-template-columns: auto minmax(0, 1fr);
    align-items: baseline;
    column-gap: var(--space-3);
    width: 100%;
    min-height: 2.5rem;
    padding: 0.5rem 0.65rem;
    border: 1px solid var(--border);
    border-radius: var(--r-sm);
    background: var(--surface);
    color: var(--text-1);
    font: inherit;
    font-size: var(--text-sm);
    text-align: start;
    cursor: pointer;
  }
  .choice:focus-visible { outline: 2px solid var(--focus-ring); outline-offset: 1px; }
  .choice:active:not(:disabled), .choice.picked { border-color: var(--accent); background: var(--accent-soft); }
  .choice:disabled { cursor: default; opacity: 0.6; }
  @media (hover: hover) {
    .choice:hover:not(:disabled) { border-color: var(--border-strong); background: var(--accent-soft); }
  }
  .number {
    min-width: 1.35rem;
    padding: 0.05rem 0.25rem;
    border-radius: var(--r-sm);
    background: var(--sunken);
    color: var(--text-2);
    font-size: var(--text-xs);
    font-variant-numeric: tabular-nums;
    text-align: center;
  }
  .picked .number { background: var(--accent); color: var(--surface); }
  .words { display: grid; gap: 0.1rem; min-width: 0; }
  .label { overflow-wrap: anywhere; }
  .label code { font-family: var(--font-mono); font-size: 0.92em; }
  .detail { color: var(--text-3); font-size: var(--text-xs); overflow-wrap: anywhere; }
  .tag { padding: 0 0.35rem; border: 1px solid var(--accent); border-radius: var(--r-sm); color: var(--accent); font-size: var(--text-xs); font-weight: 600; white-space: nowrap; }
  @media (max-width: 40rem) {
    .choice { min-height: 2.75rem; }
  }
</style>
