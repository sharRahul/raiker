<script lang="ts">
  /**
   * How long an answer took and how fast it was written, once it has ended:
   * "12.4 s · 38 tok/s". Both come from the turn's own records, so a reopened
   * conversation says the same. A part nothing measured is left out.
   */
  import type { TurnReceipt } from "../generated/apiContract";
  import { readReceipt } from "../readReceipt";
  import { speedLine, speedSentence } from "../turnReceipt";

  let { sessionId, turnId }: { sessionId: string; turnId: string } = $props();
  let receipt = $state<TurnReceipt | null>(null);
  let place = $state<HTMLElement>();
  let near = $state(typeof IntersectionObserver === "undefined");

  // A long conversation asks only for the answers that come near the screen.
  $effect(() => {
    if (near || !place) return;
    const observer = new IntersectionObserver((entries) => {
      if (entries.some((entry) => entry.isIntersecting)) near = true;
    }, { rootMargin: "400px" });
    observer.observe(place);
    return () => observer.disconnect();
  });
  $effect(() => {
    if (!near) return;
    let cancelled = false;
    void readReceipt(sessionId, turnId).then(
      (value) => { if (!cancelled) receipt = value; },
      () => { if (!cancelled) receipt = null; },
    );
    return () => { cancelled = true; };
  });
  const line = $derived(receipt === null ? null : speedLine(receipt));
</script>

<span class="turn-speed" bind:this={place} data-testid="turn-speed">
  {#if line !== null && receipt !== null}
    <span aria-hidden="true" title={speedSentence(receipt) ?? undefined}>{line}</span>
    <span class="sr-only">{speedSentence(receipt)}</span>
  {/if}
</span>

<style>
  .turn-speed { min-height: 1px; min-width: 1px; margin-inline-start: var(--space-2); color: var(--text-3); font-size: var(--text-xs); font-variant-numeric: tabular-nums; white-space: nowrap; }
</style>
