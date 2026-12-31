<script lang="ts">
  import type { ModelReadinessView } from "../apiTypes";
  import SetupStrip from "./SetupStrip.svelte";
  import { blocksSending, openModelSetup } from "../modelReadiness.svelte";

  let {
    readiness,
    draftPreserved = false,
  }: {
    readiness: ModelReadinessView | null;
    draftPreserved?: boolean;
  } = $props();

  // BUG-238 — a model whose observation aged out is set up; Raiker is
  // confirming it, and the turn runs either way. Saying "Set up model" there
  // asked the owner to redo work they had already done, and disabled Send while
  // they thought about it. A real failure still gets the full strip.
  // Aged out, or never looked at: either way the server takes the check before
  // it admits the turn, so this is a note rather than a job for the owner.
  const confirming = $derived(!blocksSending(readiness));
</script>

{#if readiness && !readiness.ready}
  {#if confirming}
    <!-- FIXED-1398 — nothing was checking: an aged-out observation sat here as
         "Checking this model" for as long as the page stayed open. The check
         happens when a turn is sent, so the note says that. -->
    <p class="rechecking" role="status">Not checked recently — it is checked when you send.</p>
  {:else}
    <!-- Quiet UI — the summary and the one button that fixes it; how to fix
         it is the tooltip here and the whole of the dialog the button opens. -->
    <SetupStrip title={readiness.remediation}>
      <strong>{readiness.summary}</strong>
      {#if draftPreserved}<span class="draft">Your draft is preserved.</span>{/if}
      {#snippet action()}
        <button type="button" onclick={() => openModelSetup(null, readiness)}>Set up model</button>
      {/snippet}
    </SetupStrip>
  {/if}
{/if}

<style>
  .rechecking { margin: 0; font-size: var(--text-xs); color: var(--text-3); }
  @media (max-width: 63.9rem) {
    /* Revalidation does not block sending, so compact composers omit this
       informational line. A real failure keeps the full actionable strip. */
    .rechecking { display: none; }
  }
</style>
