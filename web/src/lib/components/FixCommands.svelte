<script lang="ts">
  import type { FixCommand } from "../fixCommands";
  import Icon from "./Icon.svelte";

  let { commands, heading = "On the computer running Raiker" }: { commands: FixCommand[]; heading?: string } = $props();
  let copiedIndex = $state<number | null>(null);

  async function copy(index: number) {
    try {
      await navigator.clipboard.writeText(commands[index].command);
      copiedIndex = index;
      setTimeout(() => { if (copiedIndex === index) copiedIndex = null; }, 2_000);
    } catch {
      copiedIndex = null;
    }
  }
</script>

<div class="fix-commands" data-testid="fix-commands">
  <p class="fix-heading">{heading}</p>
  <ol>
    {#each commands as item, index (item.command)}
      <li>
        <span class="fix-label">{item.label}</span>
        <span class="fix-line">
          <code>{item.command}</code>
          <button type="button" class="btn btn-ghost btn-sm copy" aria-label={`Copy: ${item.command}`} onclick={() => void copy(index)}>
            <Icon name={copiedIndex === index ? "check" : "copy"} size="sm" />
            <span class="copy-word">{copiedIndex === index ? "Copied" : "Copy"}</span>
          </button>
        </span>
      </li>
    {/each}
  </ol>
  <span class="sr-only" role="status" aria-live="polite">{copiedIndex === null ? "" : "Command copied"}</span>
</div>

<style>
  .fix-commands { display: grid; gap: var(--space-1); font-size: var(--text-xs); color: var(--text-2); }
  .fix-heading { margin: 0; font-weight: 500; color: var(--text-1); }
  ol { margin: 0; padding-left: 1.2rem; display: grid; gap: var(--space-2); }
  .fix-line { display: flex; align-items: center; gap: var(--space-1); margin-top: 0.2rem; flex-wrap: wrap; }
  code { background: var(--sunken); border-radius: var(--r-sm); padding: 0.2rem 0.4rem; font-size: var(--text-xs); word-break: break-all; }
  .copy { min-height: var(--control-min-h); }
</style>
