<script lang="ts">
  /**
   * How long an answer took and how fast it was written, once it has ended:
   * "12.4 s · 38 tok/s". Both come from the turn's own records, so a reopened
   * conversation says the same. A part nothing measured is left out.
   */
  import type { TurnReceipt } from "../generated/apiContract";
  import { nearScreen } from "../nearScreen.svelte";
  import { readReceipt } from "../readReceipt";
  import { speedLine, speedSentence } from "../turnReceipt";

  let { sessionId, turnId }: { sessionId: string; turnId: string } = $props();
  let receipt = $state<TurnReceipt | null>(null);
  const place = nearScreen();
  $effect(() => {
    if (!place.near) return;
    let cancelled = false;
    void readReceipt(sessionId, turnId).then(
      (value) => { if (!cancelled) receipt = value; },
      () => { if (!cancelled) receipt = null; },
    );
    return () => { cancelled = true; };
  });
  const line = $derived(receipt === null ? null : speedLine(receipt));
</script>

<span class="turn-speed" {@attach place.watch} data-testid="turn-speed">
  {#if line !== null && receipt !== null}
    <span aria-hidden="true" title={speedSentence(receipt) ?? undefined}>{line}</span>
    <span class="sr-only">{speedSentence(receipt)}</span>
  {/if}
</span>

<style>
  .turn-speed { min-height: 1px; min-width: 1px; margin-inline-start: var(--space-2); color: var(--text-3); font-size: var(--text-xs); font-variant-numeric: tabular-nums; white-space: nowrap; }
</style>
