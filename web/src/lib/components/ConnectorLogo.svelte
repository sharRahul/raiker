<script lang="ts">
  import { channelGlyph, serviceMark } from "../brandMarks";
  import Icon from "./Icon.svelte";

  /**
   * A connector's brand mark, from the marks bundled in public/connector-logos
   * (sources in its README), a drawn icon for Raiker's own channels, or its
   * initial where no redistributable mark exists. Never fetched from the service: the page
   * makes no request a connector has not been asked to make.
   */
  let { id, name, size = 28 }: { id: string; name: string; size?: number } = $props();
  const source = $derived(serviceMark(id));
  const glyph = $derived(channelGlyph(id));
  let failed = $state<string | undefined>();
  const initial = $derived((name.trim()[0] ?? "?").toUpperCase());
</script>

<span class="connector-logo" class:marked={Boolean(source) && source !== failed} data-connector={id} role="img" aria-label={`${name} logo`} style={`--logo-size:${size}px`}>
  {#if source && source !== failed}
    <img src={source} alt="" onerror={() => (failed = source)} />
  {:else if glyph}
    <Icon name={glyph} size="sm" />
  {:else}
    <span class="initial" aria-hidden="true">{initial}</span>
  {/if}
</span>

<style>
  .connector-logo { width: var(--logo-size); height: var(--logo-size); flex: 0 0 var(--logo-size); display: inline-grid; place-items: center; border-radius: var(--r-sm, 6px); border: 1px solid var(--border); background: var(--surface); color: var(--text-2); overflow: hidden; }
  /* Brand marks are drawn for a light ground. */
  .connector-logo.marked { background: var(--brand-white); }
  img { width: 64%; height: 64%; object-fit: contain; }
  .initial { font-weight: 600; font-size: calc(var(--logo-size) * 0.46); color: var(--text-2); line-height: 1; }
</style>
