<!--
  Which toolset the next turn is limited to, beside the prompt it applies to.
  Nothing is shown for all tools, the ordinary case.
-->
<script lang="ts">
  import Icon from "./Icon.svelte";
  import type { ToolsetChoice } from "../toolsetChoice.svelte";

  let { choice, disabled = false }: { choice: ToolsetChoice; disabled?: boolean } = $props();
  const name = $derived(choice.selected?.name ?? "Removed toolset");
</script>

{#if choice.state === "ready" && choice.selectedId !== null}
  <div class="toolset-line">
    <span class="chip" class:broken={choice.broken} data-testid="toolset-chip" title={choice.selected?.description ?? ""}>
      <Icon name={choice.broken ? "warning" : "tool"} size="sm" />
      <span>{choice.broken ? `${name}: it could not be read, so no optional tools are offered` : `${name} tools only`}</span>
      <button type="button" aria-label="Use all tools" {disabled} onclick={() => choice.choose(null)}><Icon name="x" size="sm" /></button>
    </span>
  </div>
{/if}

<style>
  .toolset-line { display: flex; margin-bottom: var(--space-2); }
  .chip {
    display: inline-flex; align-items: center; gap: 0.35rem; padding: 0.25rem 0.3rem 0.25rem 0.55rem;
    border: 1px solid var(--border-strong); border-radius: var(--r-pill); background: var(--sunken);
    color: var(--text-1); font-size: var(--text-xs); overflow-wrap: anywhere;
  }
  .broken { border-color: var(--warn-border, var(--border-strong)); background: var(--warn-soft); }
  button {
    display: inline-flex; align-items: center; justify-content: center; min-width: 24px; min-height: 24px; padding: 0;
    border: 0; border-radius: var(--r-pill); background: none; color: var(--text-2); cursor: pointer;
  }
  button:hover:not(:disabled) { color: var(--text-1); background: var(--surface); }
  button:focus-visible { outline: 2px solid var(--focus-ring); outline-offset: 1px; }
</style>
