<script lang="ts">
  import { TOAST_MS, dismissToast, runToastAction, toastState } from "../toast.svelte";

  // Both live regions stay mounted so a screen reader hears the first toast
  // too; only the text inside them changes.
  const toast = $derived(toastState.current);
</script>

<div class="toast-host">
  <div role="status" aria-live="polite" aria-atomic="true">
    {#if toast && toast.kind === "success"}
      {#key toast.id}
        <div class="toast success" style="--toast-ms: {TOAST_MS}ms">
          <div class="row">
            <span class="message">{toast.message}</span>
            {#if toast.action}
              <button type="button" class="action" onclick={() => void runToastAction()}>{toast.action.label}</button>
            {/if}
            <button type="button" class="close" aria-label="Dismiss" onclick={dismissToast}>×</button>
          </div>
          <span class="timer" aria-hidden="true"><i></i></span>
        </div>
      {/key}
    {/if}
  </div>
  <div role="alert" aria-atomic="true">
    {#if toast && toast.kind === "error"}
      {#key toast.id}
        <div class="toast error" style="--toast-ms: {TOAST_MS}ms">
          <div class="row">
            <span class="dot" aria-hidden="true"></span>
            <span class="message">{toast.message}</span>
            {#if toast.action}
              <button type="button" class="action" onclick={() => void runToastAction()}>{toast.action.label}</button>
            {/if}
            <button type="button" class="close" aria-label="Dismiss" onclick={dismissToast}>×</button>
          </div>
          <span class="timer" aria-hidden="true"><i></i></span>
        </div>
      {/key}
    {/if}
  </div>
</div>

<style>
  /* Calm and minimal: one quiet surface, no coloured frame. An error carries a
     small dot; a thin bar shows how long the message stays. */
  .toast-host {
    position: fixed;
    z-index: var(--z-toast);
    right: var(--space-4);
    bottom: var(--space-4);
    max-width: min(24rem, calc(100vw - 2 * var(--space-4)));
    pointer-events: none;
  }
  .toast {
    pointer-events: auto;
    display: grid;
    gap: var(--space-2);
    padding: var(--space-3) var(--space-3) var(--space-2);
    border: 1px solid var(--popup-edge);
    border-radius: var(--popup-radius);
    background: var(--popup-bg);
    color: var(--popup-text);
    font-size: var(--text-sm);
    overflow-wrap: anywhere;
  }
  .row {
    display: flex;
    align-items: center;
    gap: var(--space-2);
  }
  .message { flex: 1; }
  .dot {
    width: 8px;
    height: 8px;
    flex: none;
    border-radius: 50%;
    background: var(--popup-danger);
  }
  .close {
    border: 0;
    background: none;
    color: inherit;
    opacity: 0.75;
    cursor: pointer;
    font: inherit;
    line-height: 1;
    padding: var(--space-1);
  }
  .close:hover { opacity: 1; }
  .action {
    border: 0;
    background: none;
    color: inherit;
    font: inherit;
    font-weight: 600;
    text-decoration: underline;
    text-underline-offset: 3px;
    cursor: pointer;
    padding: var(--space-1);
  }
  .timer {
    display: block;
    height: 2px;
    border-radius: 2px;
    background: var(--popup-timer-track);
    overflow: hidden;
  }
  .timer i {
    display: block;
    height: 100%;
    background: var(--popup-timer-fill);
    transform-origin: left;
  }
  @media (prefers-reduced-motion: no-preference) {
    .toast { animation: toast-in var(--motion-calm) var(--ease-calm); }
    .timer i { animation: toast-timer var(--toast-ms) linear forwards; }
  }
  @keyframes toast-in {
    from { opacity: 0; }
  }
  @keyframes toast-timer {
    from { transform: scaleX(1); }
    to { transform: scaleX(0); }
  }
</style>
