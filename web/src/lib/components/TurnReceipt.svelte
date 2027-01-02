<script lang="ts">
  /**
   * QUI-F16 — the task receipt: one expandable line at the end of a turn.
   *
   * Model · approximate cost · what was read · what changed or was sent, with
   * the approval time · what left this computer. Read from the receipt the
   * runtime builds from the turn's audit events, so it makes the governed
   * promise visible on every task without a word of it coming from the model.
   * A receipt that cannot be read is simply not shown: the outcome line and the
   * evidence below still say how the turn ended.
   */
  import type { TurnReceipt } from "../generated/apiContract";
  import { nearScreen } from "../nearScreen.svelte";
  import { readReceipt } from "../readReceipt";
  import { receiptLine, receiptRows, turnSummaryParts } from "../turnReceipt";

  /** `summary`: only what the turn did, and nothing at all for a plain answer. */
  let {
    sessionId,
    turnId,
    summary = false,
    onusepath,
  }: {
    sessionId: string;
    turnId: string;
    summary?: boolean;
    /** Put a corrected path in the composer. Offered after the same read failed twice. */
    onusepath?: (path: string, missing: string) => void;
  } = $props();

  let receipt = $state<TurnReceipt | null>(null);
  const place = nearScreen();
  $effect(() => {
    if (!place.near) return;
    let cancelled = false;
    void readReceipt(sessionId, turnId)
      .then((value) => {
        if (!cancelled) receipt = value;
      })
      .catch(() => {
        if (!cancelled) receipt = null;
      });
    return () => {
      cancelled = true;
    };
  });
</script>

{#if !place.near}<div {@attach place.watch}></div>{/if}
{#if receipt !== null && (!summary || turnSummaryParts(receipt).length > 0)}
  <details class="receipt" data-testid="turn-receipt">
    <summary><span class="sr-only">Receipt: </span>{summary ? turnSummaryParts(receipt).join(" · ") : receiptLine(receipt)}</summary>
    <dl>
      {#each receiptRows(receipt) as row (row.label)}
        <dt>{row.label}</dt>
        <dd>{row.value}</dd>
      {/each}
    </dl>
  </details>
  {#each receipt.failed_reads.filter((read) => read.suggestions.length > 0) as read (read.path)}
    <p class="correction" role="status">
      <code>{read.path}</code> was not found, {read.times} times. Did you mean
      {#each read.suggestions as path, index (index)}
        {#if onusepath}
          <button type="button" class="btn btn-sm" onclick={() => onusepath(path, read.path)}>{path}</button>
        {:else}<code>{path}</code>{/if}
      {/each}
    </p>
  {/each}
{/if}

<style>
  .correction{margin:var(--space-2) 0 0;font-size:var(--text-xs);color:var(--text-2);display:flex;flex-wrap:wrap;align-items:center;gap:var(--space-2)}
  .receipt{margin:var(--space-1) 0 0;font-size:var(--text-xs);color:var(--text-3)}
  .receipt summary{cursor:pointer;list-style:none;width:fit-content;max-width:100%}
  .receipt summary::-webkit-details-marker{display:none}
  .receipt summary::before{content:"▸";display:inline-block;margin-inline-end:.35rem;transition:transform var(--motion-fast) var(--ease)}
  .receipt[open] summary::before{transform:rotate(90deg)}
  .receipt summary:hover{color:var(--text-2)}
  dl{display:grid;grid-template-columns:max-content 1fr;gap:.2rem var(--space-3);margin:var(--space-2) 0 0;padding:var(--space-2) var(--space-3);border:1px solid var(--border);border-radius:var(--r-sm);background:var(--sunken)}
  dt{font-weight:500;color:var(--text-2)}
  dd{margin:0;color:var(--text-2)}
</style>
