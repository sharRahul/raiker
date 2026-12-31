<script lang="ts">
  import type { Snippet } from "svelte";
  /**
   * What stands between the owner and sending, inside the composer it stops:
   * one sentence, and the one control that fixes it. Chat, Build and Tasks use
   * it for the model that answers; Design for the model that draws.
   */
  let { title = undefined, children, action }: { title?: string; children: Snippet; action: Snippet } = $props();
</script>

<div class="readiness-strip" role="status" {title}>
  <span class="indicator" aria-hidden="true"></span>
  <div class="copy">{@render children()}</div>
  {@render action()}
</div>

<style>
  .readiness-strip { display: grid; grid-template-columns: auto minmax(0, 1fr) auto; align-items: center; gap: .65rem; padding: .62rem .72rem; border: 1px solid var(--warn-border, var(--neutral-border)); border-radius: var(--r-md); background: var(--warn-soft, var(--sunken)); color: var(--text-2); }
  .indicator { width: .52rem; height: .52rem; border-radius: 50%; background: var(--warn); box-shadow: 0 0 0 .2rem color-mix(in srgb, var(--warn) 16%, transparent); }
  .copy { min-width: 0; display: flex; flex-wrap: wrap; align-items: baseline; gap: .2rem .5rem; font-size: var(--text-xs); }
  .copy :global(strong) { color: var(--text-1); }
  .copy :global(.draft) { color: var(--text-3); }
  .readiness-strip > :global(:is(button, a)) { border: 1px solid transparent; border-radius: var(--r-pill); display: inline-flex; align-items: center; padding: 0 .62rem; min-height: var(--control-min-h); background: var(--control-fill); color: var(--text-1); font: inherit; font-size: var(--text-xs); font-weight: 500; text-decoration: none; white-space: nowrap; cursor: pointer; }
  .readiness-strip > :global(:is(button, a):hover) { background: var(--control-fill-hover); }
  @media (max-width: 63.9rem) {
    .readiness-strip { gap: .45rem; padding: .45rem .5rem; }
    .copy :global(span) { display: none; }
  }
</style>
