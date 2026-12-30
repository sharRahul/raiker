<script lang="ts">
  /**
   * QUI-C04 — where the next message is processed, said under every composer
   * before it is sent. The full sentence is the tooltip.
   */
  import Icon from "./Icon.svelte";
  import { composerDataLabel, inferenceSentence, type InferenceLocation } from "../inferenceLocation";

  let { location, attachments = 0 }: { location: InferenceLocation | null; attachments?: number } = $props();
</script>

{#if location !== null}
  <p class="data-label" title={inferenceSentence(location)}>
    <Icon name={location.kind === "device" ? "lock" : "globe"} size="sm" />
    <span>{composerDataLabel(location, attachments)}</span>
  </p>
{/if}

<style>
  .data-label { margin: 0; display: inline-flex; align-items: center; gap: var(--space-1); font-size: var(--text-xs); color: var(--text-3); }
</style>
