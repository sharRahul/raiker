<script lang="ts">
  /*
   * 2026-12-14 — best recovery. While signed in, Raiker's own host is asked
   * every few seconds whether it still answers. When it stops, a banner says
   * so at once, keeps trying by itself, and says when it is back — instead of
   * the owner finding out only when a message fails.
   */
  import { localTime } from "../format";
  import { onDestroy, onMount } from "svelte";
  import { health } from "../api";
  import Icon from "./Icon.svelte";
  import FixCommands from "./FixCommands.svelte";
  import { unreachableFixCommands } from "../fixCommands";
  let showFix = $state(false);

  let {
    intervalMs = 5_000,
    probe = health,
  }: {
    intervalMs?: number;
    probe?: () => Promise<unknown>;
  } = $props();

  let down = $state(false);
  let back = $state(false);
  let attempts = $state(0);
  let since = $state<string | null>(null);
  let lastError = $state("");
  let misses = 0;
  let timer: ReturnType<typeof setTimeout> | null = null;
  let backTimer: ReturnType<typeof setTimeout> | null = null;
  let copied = $state(false);

  async function check() {
    try {
      await probe();
      misses = 0;
      if (down) {
        down = false;
        back = true;
        backTimer = setTimeout(() => (back = false), 4_000);
      }
      attempts = 0;
    } catch (error) {
      misses += 1;
      lastError = error instanceof Error ? error.message : String(error);
      // Two misses in a row, so one dropped request is not an outage.
      if (misses >= 2 && !down) {
        down = true;
        back = false;
        since = localTime(new Date());
      }
      if (down) attempts += 1;
    } finally {
      schedule();
    }
  }

  function schedule() {
    if (timer !== null) clearTimeout(timer);
    timer = setTimeout(() => void check(), intervalMs);
  }

  function tryNow() {
    if (timer !== null) clearTimeout(timer);
    void check();
  }

  async function copyDetails() {
    const text = [
      "Raiker stopped answering this page.",
      `Address: ${location.origin}/api/health`,
      `Since: ${since ?? "unknown"}`,
      `Reconnect attempts: ${attempts}`,
      `Last error: ${lastError || "no answer"}`,
    ].join("\n");
    try {
      await navigator.clipboard.writeText(text);
      copied = true;
      setTimeout(() => (copied = false), 2_000);
    } catch {
      copied = false;
    }
  }

  onMount(schedule);
  onDestroy(() => {
    if (timer !== null) clearTimeout(timer);
    if (backTimer !== null) clearTimeout(backTimer);
  });
</script>

{#if down}
  <div class="connection-banner down" role="alert" data-testid="connection-banner">
    <Icon name="warning" size="sm" />
    <span class="text">
      <strong>Raiker stopped answering</strong> (since {since}). Reconnecting by itself — attempt {attempts}. Your drafts are kept.
    </span>
    <button type="button" class="btn btn-primary btn-sm" onclick={tryNow}>Try now</button>
    <button type="button" class="btn btn-ghost btn-sm" onclick={() => void copyDetails()}>{copied ? "Copied" : "Copy details"}</button>
    <button type="button" class="btn btn-ghost btn-sm" aria-expanded={showFix} onclick={() => (showFix = !showFix)}>How to fix</button>
    {#if showFix}<div class="fix"><FixCommands commands={unreachableFixCommands(location.origin)} /></div>{/if}
  </div>
{:else if back}
  <div class="connection-banner back" role="status" data-testid="connection-banner">
    <Icon name="check" size="sm" />
    <span class="text"><strong>Raiker is back.</strong> Anything that failed can be sent again.</span>
  </div>
{/if}

<style>
  .connection-banner {
    position: fixed;
    /* Below the top bar, which shares this layer and would cover it. */
    top: calc(var(--topbar-h) + 0.5rem);
    inset-inline: 0.75rem;
    margin-inline: auto;
    width: fit-content;
    z-index: var(--z-popover);
    display: flex;
    align-items: center;
    gap: 0.6rem;
    max-width: 46rem;
    padding: 0.5rem 0.75rem;
    border-radius: var(--r-md);
    border: 1px solid var(--border);
    background: var(--surface);
    box-shadow: var(--shadow-2);
    font-size: var(--text-sm);
    color: var(--text-1);
  }
  .connection-banner.down { border-color: var(--warn-border, var(--border)); background: var(--warn-soft, var(--surface)); }
  /* Wide enough to read: on a phone the buttons go below it. */
  .text { flex: 1 1 14rem; min-width: 0; }
  .connection-banner.down { flex-wrap: wrap; }
  .fix { flex-basis: 100%; }
  @media (max-width: 40rem) { .text { flex-basis: 80%; } }
</style>
