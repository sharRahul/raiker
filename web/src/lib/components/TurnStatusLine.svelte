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
    <span class="dots" aria-hidden="true"><i></i><i></i><i></i></span>
    {#key status.label}<span class="label shimmer-text">{status.label}…</span>{/key}
  </p>
{:else if !streaming && toolCount > 0}
  <p class="turn-status settled">Used {toolCount} {toolCount === 1 ? "tool" : "tools"}</p>
{/if}

<style>
  .turn-status {
    display: flex;
    align-items: center;
    gap: var(--space-2, 0.5rem);
    margin: 0 0 var(--space-2, 0.5rem);
    min-height: 1.25rem;
    font-size: var(--text-sm);
    color: var(--text-2);
  }
  .label {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    /* The label swaps in place: a short cross-fade rather than a jump. */
    animation: status-swap 180ms var(--ease, ease-out);
  }
  .settled {
    color: var(--text-3);
    font-size: var(--text-xs);
  }
  .warn .label {
    color: var(--warning);
  }
  .dots {
    display: inline-flex;
    gap: 3px;
  }
  .dots i {
    width: 5px;
    height: 5px;
    border-radius: 50%;
    background: var(--accent);
    animation: status-dot 1.1s var(--ease, ease-in-out) infinite;
  }
  .warn .dots i {
    background: var(--warning);
  }
  .dots i:nth-child(2) { animation-delay: 0.15s; }
  .dots i:nth-child(3) { animation-delay: 0.3s; }
  .shimmer-text {
    background: linear-gradient(90deg, var(--text-3) 0%, var(--text-1, currentColor) 50%, var(--text-3) 100%);
    background-size: 200% 100%;
    -webkit-background-clip: text;
    background-clip: text;
    color: transparent;
    animation: status-shimmer 1.8s linear infinite;
  }
  .warn .shimmer-text {
    background: none;
    color: var(--warning);
  }
  @keyframes status-dot {
    0%, 80%, 100% { transform: translateY(0); opacity: 0.45; }
    40% { transform: translateY(-3px); opacity: 1; }
  }
  @keyframes status-shimmer {
    from { background-position: 100% 0; }
    to { background-position: -100% 0; }
  }
  @keyframes status-swap {
    from { opacity: 0.3; }
    to { opacity: 1; }
  }
  @media (prefers-reduced-motion: reduce) {
    .dots i, .shimmer-text, .label { animation: none; }
    .shimmer-text { background: none; color: var(--text-2); }
  }
</style>
