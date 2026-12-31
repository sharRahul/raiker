<script lang="ts">
  /*
   * B17 / C13, 03 Composer execution states (2026-11-07) — the composer's row
   * for a turn that is *already running*.
   *
   * What the turn is doing, and each step it took, is written in the
   * conversation, so the composer does not repeat either (the owner's requests,
   * 2026-12-30 and 2026-12-31); a screen reader still hears the current step
   * here, where focus is. It carries no input or Stop button:
   * the prompt queues follow-ups while a turn runs, and Send becomes Stop in
   * its own place (`RunSendButton`). Stop and steer are both governed by
   * `RunningTurn`; neither grants anything.
   */
  import type { RunningTurn } from "../runningTurn.svelte";

  let {
    control,
    activity = "",
  }: {
    control: RunningTurn;
    /** QUI-C03 — what the turn is doing now, from its own events (`workingLine`). */
    activity?: string;
  } = $props();
</script>

<div class="running">
<div class="turn-control" data-testid="turn-control">
  <p class="sr-only" role="status" aria-live="polite">{activity !== "" ? `${activity}…` : "Working…"}</p>
</div>

{#if control.stopping}
  <p class="control-note" role="status">
    Stop requested. The turn ends at its next safe boundary and keeps what it has already done.
  </p>
{/if}
{#if control.error}
  <p class="control-note error" role="alert">{control.error}</p>
{/if}
</div>

<style>
  /* One column across the card: the bar it sits in is a row. */
  .running { display: flex; flex-direction: column; gap: var(--space-1); width: 100%; min-width: 0; }
  .turn-control {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    width: 100%;
    min-width: 0;
  }
  .control-note {
    margin: 0;
    font-size: var(--text-sm);
    color: var(--text-2);
  }
  .control-note.error {
    color: var(--danger);
  }
</style>
