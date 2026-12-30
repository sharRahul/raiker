<script lang="ts">
  import { modelMaker, PROVIDER_MARKS } from "../brandMarks";
  import { providerName } from "../format";

  /**
   * Neutral marks for the runtimes that publish no redistributable logo.
   *
   * One anonymous square for all of them would identify four different rows by
   * the same picture, which is no picture at all. These are drawn
   * from what the runtime *is*: stacked layers for MLX's arrays, and a plug for
   * any OpenAI-compatible endpoint the owner points Raiker at.
   */
  const NEUTRAL_MARKS: Record<string, string> = {
    mlx: "M12 3 3 7.5 12 12l9-4.5zM3 12l9 4.5L21 12M3 16.5 12 21l9-4.5",
    "openai-compatible": "M10 13.5 7.5 16a3.5 3.5 0 1 1-5-5l2.5-2.5M14 10.5 16.5 8a3.5 3.5 0 1 1 5 5L19 15.5M9 15l6-6",
  };

  let { provider, model = null, size = 18 }: {
    provider: string;
    /** On a row about one model, its maker's mark: the row's words name the provider. */
    model?: string | null;
    size?: number;
  } = $props();
  const maker = $derived(modelMaker(model));
  const label = $derived(`${maker?.name ?? providerName(provider)} logo`);
  const source = $derived(maker?.src ?? PROVIDER_MARKS[provider]);
  let failedSource = $state<string | undefined>();
  const mark = $derived(NEUTRAL_MARKS[provider] ?? "M5 5h14v14H5zM8.5 8.5h7v7h-7z");
</script>

<span class="provider-logo" class:marked={Boolean(source) && source !== failedSource} data-provider={provider} role="img" aria-label={label} style={`--logo-size:${size}px`}>
  {#if source && source !== failedSource}
    <img src={source} alt="" onerror={() => (failedSource = source)} />
  {:else}
    <svg viewBox="0 0 24 24" aria-hidden="true"><path d={mark} /></svg>
  {/if}
</span>

<style>
  .provider-logo { width: var(--logo-size); height: var(--logo-size); flex: 0 0 var(--logo-size); display: inline-grid; place-items: center; border-radius: 5px; background: var(--surface); color: var(--text-1); overflow: hidden; }
  /* Brand marks are drawn for a light ground, and many are near black. */
  .provider-logo.marked { background: var(--brand-white); }
  img { width: 82%; height: 82%; object-fit: contain; }
  svg { width: 78%; height: 78%; fill: none; stroke: currentColor; stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; }
</style>
