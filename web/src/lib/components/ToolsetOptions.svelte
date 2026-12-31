<!--
  The toolset choices at the top of a composer's Tools menu. A set only leaves
  tools out: it turns nothing on and answers no approval, and the menu says so
  where the choice is made.
-->
<script lang="ts">
  import Icon from "./Icon.svelte";
  import type { ToolsetChoice } from "../toolsetChoice.svelte";

  let { choice, onchosen }: { choice: ToolsetChoice; onchosen: () => void } = $props();

  function choose(toolsetId: string | null) {
    choice.choose(toolsetId);
    onchosen();
  }
</script>

{#snippet option(id: string | null, name: string, hint: string)}
  <button type="button" role="menuitemradio" class="menu-item option" aria-checked={choice.selectedId === id}
    aria-label={name} title={hint} onclick={() => choose(id)}>
    <span class="tick">{#if choice.selectedId === id}<Icon name="check" size="sm" />{/if}</span>
    <span>{name}</span>
  </button>
{/snippet}

<div role="group" aria-label="Toolset" class="toolsets">
  <p class="group-label">Toolset: which tools this conversation may use</p>
  {#if choice.state === "ready"}
    {@render option(null, "All tools", "Every tool your permissions allow.")}
    {#each choice.sets as set (set.toolset_id)}
      {@render option(set.toolset_id, set.name, set.problem === null ? set.description : "This set could not be read, so it offers no optional tools.")}
    {/each}
    <a role="menuitem" class="menu-item option" href="#/capabilities?category=toolsets" onclick={onchosen}><span class="tick"></span>Edit toolsets</a>
  {:else}
    <p class="group-label" role="status">{choice.state === "loading" ? "Reading your toolsets…" : "Your toolsets could not be read. This conversation keeps the one it has."}</p>
  {/if}
</div>

<style>
  .toolsets { display: grid; gap: 1px; padding-bottom: 0.3rem; margin-bottom: 0.3rem; border-bottom: 1px solid var(--border); }
  .group-label { margin: 0; padding: 0.1rem 0.45rem 0.25rem; color: var(--text-2); font-size: var(--text-xs); }
  .option {
    display: grid; grid-template-columns: 1rem minmax(0, 1fr); align-items: center; gap: 0.5rem;
    padding: 0.35rem 0.45rem; border-radius: var(--r-sm); color: var(--text-1); font-size: var(--text-sm);
    text-align: left; text-decoration: none; overflow-wrap: anywhere;
  }
  .tick { display: inline-flex; color: var(--accent); }
</style>
