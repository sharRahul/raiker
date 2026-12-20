<script lang="ts">
  /**
   * The session status bar, as Hermes Agent keeps one at the foot of its
   * screen: the model, how full the context is, and the prompt cache. One
   * line for the conversation instead of a footer under every answer. Cost
   * and token counts are on /usage; nothing here is a control.
   */
  import type { ContextUsageView } from "../generated/apiContract";
  import { modelName } from "../modelPresentation";

  let {
    model,
    contextPercent,
    usage,
    usedTokens = 0,
  }: { model: string; contextPercent: number | null; usage: ContextUsageView | null; usedTokens?: number } = $props();

  function compact(count: number): string {
    if (count < 1000) return String(count);
    if (count < 1_000_000) return `${(count / 1000).toFixed(count < 10_000 ? 1 : 0)}k`;
    return `${(count / 1_000_000).toFixed(1)}M`;
  }

  /** Share of this conversation's input served from the provider's cache, when it reports one. */
  const cachePercent = $derived.by(() => {
    const input = usage?.session_input_tokens ?? 0;
    const read = usage?.session_cache_read_tokens ?? 0;
    return input > 0 && read > 0 ? Math.round((read / input) * 100) : null;
  });
  const contextTone = $derived(
    contextPercent === null ? "" : contextPercent >= 85 ? "high" : contextPercent >= 60 ? "mid" : "",
  );
</script>

{#if model}
  <p class="status-bar" aria-label="Conversation status">
    <span>{modelName(model)}</span>
    {#if contextPercent !== null}
      <span class={contextTone} title="How full the model's context window is. /compress makes room.">
        Context {Math.round(contextPercent)}%
      </span>
    {:else if usedTokens > 0}
      <!-- The model's window size is not known, so no percentage is invented. -->
      <span title="This model does not report its context window size, so only the count is shown.">
        Context {compact(usedTokens)} tokens
      </span>
    {/if}
    {#if cachePercent !== null}
      <span title="Share of this conversation's input the provider served from its cache.">Cache {cachePercent}%</span>
    {/if}
  </p>
{/if}

<style>
  .status-bar {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-3);
    margin: var(--space-1) 0 0;
    padding: 0 var(--space-2);
    font-size: var(--text-xs);
    color: var(--text-3);
  }
  .status-bar span + span::before {
    content: "·";
    margin-inline-end: var(--space-3);
  }
  .mid { color: var(--text-2); }
  .high { color: var(--danger); }
</style>
