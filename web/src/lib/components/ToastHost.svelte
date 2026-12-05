<script lang="ts">
  import { dismissToast, toastState } from "../toast.svelte";

  // Both live regions stay mounted so a screen reader hears the first toast
  // too; only the text inside them changes.
  const toast = $derived(toastState.current);
</script>

<div class="toast-host">
  <div role="status" aria-live="polite" aria-atomic="true">
    {#if toast && toast.kind === "success"}
      {#key toast.id}
        <div class="toast success">
          <span>{toast.message}</span>
          <button type="button" class="close" aria-label="Dismiss" onclick={dismissToast}>×</button>
        </div>
      {/key}
    {/if}
  </div>
  <div role="alert" aria-atomic="true">
    {#if toast && toast.kind === "error"}
      {#key toast.id}
        <div class="toast error">
          <span>{toast.message}</span>
          <button type="button" class="close" aria-label="Dismiss" onclick={dismissToast}>×</button>
        </div>
      {/key}
    {/if}
  </div>
</div>

<style>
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
    display: flex;
    align-items: flex-start;
    gap: var(--space-2);
    padding: var(--space-2) var(--space-3);
    border: 1px solid var(--ok-border);
    border-radius: var(--r-md);
    background: var(--surface-raised);
    color: var(--text-1);
    box-shadow: var(--shadow-1);
    overflow-wrap: anywhere;
  }
  .toast.error { border-color: var(--danger-border); }
  .toast span { flex: 1; }
  .close {
    border: 0;
    background: none;
    color: var(--text-2);
    cursor: pointer;
    font: inherit;
    line-height: 1;
    padding: 0 var(--space-1);
  }
  @media (prefers-reduced-motion: no-preference) {
    .toast { animation: toast-in 160ms ease-out; }
  }
  @keyframes toast-in {
    from { opacity: 0; transform: translateY(.4rem); }
  }
</style>
