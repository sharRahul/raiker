<script lang="ts">
  /**
   * Setup that suits the computer Raiker runs on: long forms, keys, files.
   * From another device it is one line, with a way to do it there anyway,
   * because the host accepts it. What the host refuses is hidden instead.
   * `open` keeps a form that is already in use on screen.
   */
  import type { Snippet } from "svelte";
  import Icon from "./Icon.svelte";
  import { onAnotherDevice } from "../phone.svelte";

  let { task, name, open = false, onuse, children }: {
    task: string; name: string; open?: boolean;
    /** Opens the setup somewhere else, such as a dialog, in place of `children`. */
    onuse?: () => void;
    children?: Snippet;
  } = $props();
  let here = $state(false);
  let body = $state<HTMLElement>();
  const elsewhere = onAnotherDevice();

  async function show() {
    if (onuse) return onuse();
    here = true;
    await Promise.resolve();
    requestAnimationFrame(() => body?.focus());
  }
</script>

{#if !elsewhere}
  {@render children?.()}
{:else if here || open}
  <div class="here" bind:this={body} tabindex="-1">{@render children?.()}</div>
{:else}
  <div class="computer-setup">
    <Icon name="host" size="sm" />
    <span>{task} on the computer Raiker runs on.</span>
    <button type="button" class="btn btn-ghost btn-sm" aria-label={`${name} on this device`} onclick={() => void show()}>Use this device</button>
  </div>
{/if}

<style>
  .computer-setup { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-1) var(--space-2); margin: var(--space-3) 0; color: var(--text-2); font-size: var(--text-sm); }
  .computer-setup span { flex: 0 1 auto; min-width: 0; }
  .here:focus { outline: none; }
  @media (max-width: 40rem) { .computer-setup span { flex: 1 1 12rem; } .computer-setup .btn { min-height: 2.75rem; } }
</style>
