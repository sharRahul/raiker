<script lang="ts">
  /**
   * What a running turn is doing now, in one line that changes in place:
   * "Thinking…", "Planning…", "Read file notes.md…", "Writing…", or a warning
   * while a dropped connection is being rejoined. It replaces the generic
   * "Thinking…" that sat there until the first word arrived and then vanished,
   * so the reader can tell a turn that is working from one that is stuck.
   *
   * Once the turn ends the line settles into a quiet summary of what it used,
   * or disappears when it used nothing.
   */
  import type { StreamEvent } from "../apiTypes";
  import { liveStatus } from "../turnPhases";

  let {
    events,
    streaming,
    toolCount = 0,
  }: { events: StreamEvent[]; streaming: boolean; toolCount?: number } = $props();

  const status = $derived(liveStatus(events));
</script>

{#if streaming && status.label !== "Writing"}
  <!-- While words are arriving the caret already says so; no status line. -->
  <p class="turn-status" class:warn={status.tone === "warn"} role="status" aria-live="polite">
    <span class="progress" aria-hidden="true"><i></i></span>
    {#key status.label}<span class="label">{status.label}…</span>{/key}
  </p>
{:else if !streaming && toolCount > 0}
  <p class="turn-status settled">Used {toolCount} {toolCount === 1 ? "tool" : "tools"}</p>
{/if}

<style>
  /* Calm and minimal: a thin line that moves while work happens, and one
     plain label that fades when it changes. No bouncing, no shimmer. */
  .turn-status {
    display: flex;
    flex-direction: column;
    width: 100%;
    max-width: 680px;
    gap: var(--space-2, 0.5rem);
    margin: 0 0 var(--space-2, 0.5rem);
    min-height: 1.25rem;
    font-size: var(--text-sm);
    color: var(--stream-status-text);
  }
  .progress {
    display: block;
    /* One length, whatever else the turn is showing. */
    width: 5rem;
    height: var(--stream-progress-height);
    border-radius: var(--stream-progress-height);
    background: var(--stream-progress-track);
    overflow: hidden;
  }
  .progress i {
    display: block;
    width: 40%;
    height: 100%;
    background: var(--stream-progress-fill);
    animation: status-move 1.6s var(--ease-calm) infinite;
  }
  .label {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    animation: status-swap var(--motion-calm) var(--ease-calm);
  }
  .settled {
    color: var(--text-3);
    font-size: var(--text-xs);
  }
  .warn .label {
    color: var(--warning);
  }
  .warn .progress i {
    background: var(--warning);
  }
  @keyframes status-move {
    from { transform: translateX(-100%); }
    to { transform: translateX(250%); }
  }
  @keyframes status-swap {
    from { opacity: 0; }
    to { opacity: 1; }
  }
  @media (prefers-reduced-motion: reduce) {
    .progress i, .label { animation: none; }
    .progress i { width: 100%; opacity: 0.5; }
  }
</style>
