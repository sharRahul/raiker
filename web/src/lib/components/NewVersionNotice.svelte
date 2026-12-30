<script lang="ts">
  /*
   * A newer Raiker is out. Asked for when the app opens and every hour after;
   * the host decides whether a day has passed and it should look again. Update
   * downloads the installer, or installs it on a copy that can update itself.
   */
  import { onMount } from "svelte";
  import { api } from "../api";
  import type { UpdateNotice } from "../apiTypes";
  import { AFTER_DOWNLOAD, applyHostUpdate } from "../hostUpdateApply";

  let { top = true, intervalMs = 60 * 60 * 1000 }: { top?: boolean; intervalMs?: number } = $props();

  let notice = $state<UpdateNotice | null>(null);
  let message = $state<string | null>(null);
  let confirm = $state(false);
  let busy = $state(false);
  let closed = $state(false);

  async function look() {
    // Once the owner has pressed Update, the pop-up says what happens next.
    if (message !== null) return;
    try { notice = await api.updateNotice(); }
    catch { /* The next look will say. */ }
  }

  async function install() {
    busy = true;
    const outcome = await applyHostUpdate(confirm);
    message = outcome.message;
    confirm = outcome.confirm;
    busy = false;
  }

  function later() {
    closed = true;
    if (notice?.version && message === null) void api.setUpdateNotice({ later_version: notice.version }).catch(() => undefined);
  }

  onMount(() => {
    void look();
    const timer = setInterval(() => void look(), intervalMs);
    return () => clearInterval(timer);
  });
</script>

{#if notice?.show && notice.version && !closed}
  <section class="new-version" class:top aria-label="New version">
    <div role="status">
      <strong>Raiker {notice.version} is out</strong>
      <p>{message ?? "You choose when to update."}</p>
    </div>
    <div class="actions">
      {#if notice.download && message === null}
        <a class="btn btn-primary btn-sm" href={notice.download.url} target="_blank" rel="noopener noreferrer" onclick={() => (message = AFTER_DOWNLOAD)}>Update</a>
      {:else if !notice.download && (message === null || confirm)}
        <button type="button" class="btn btn-primary btn-sm" disabled={busy} onclick={() => void install()}>
          {busy ? "Starting update…" : confirm ? "Update anyway" : "Update"}
        </button>
      {/if}
      <button type="button" class="btn btn-ghost btn-sm" onclick={later}>{message === null || confirm ? "Later" : "Close"}</button>
      <a class="more" href="#/settings?tab=updates">What's new</a>
    </div>
  </section>
{/if}

<style>
  .new-version {
    position: fixed;
    bottom: var(--space-4);
    right: var(--space-4);
    z-index: var(--z-docked);
    display: grid;
    gap: var(--space-3);
    width: min(21rem, calc(100vw - 2 * var(--space-4)));
    padding: var(--space-4);
    border: 1px solid var(--border);
    border-radius: 12px;
    box-shadow: var(--shadow-2);
    background: var(--surface);
    color: var(--text-1);
    font-size: var(--text-sm);
  }
  /* Home has its message box at the top; every other page has it at the bottom. */
  .new-version.top { bottom: auto; top: calc(var(--topbar-h) + var(--space-3)); }
  /* The model tray sits in the same corner. */
  :global(body:has(.operation-tray)) .new-version:not(.top) { bottom: 5rem; }
  p { margin: 0.25rem 0 0; }
  .actions { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-2); }
  .more { margin-left: auto; color: inherit; text-underline-offset: 3px; }
</style>
