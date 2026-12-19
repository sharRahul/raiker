<script lang="ts">
  /**
   * A connector's brand mark, from the marks bundled in public/connector-logos
   * (Simple Icons, CC0), or its initial on a neutral tile where no
   * redistributable mark exists. Never fetched from the service: the page
   * makes no request a connector has not been asked to make.
   */
  const BUNDLED = new Set<string>(["asana","atlassian","clickup","datadog","expensify","figma","github","gmail","google-calendar","huggingface","intercom","linear","notion","pagerduty","paypal","shopify","similarweb","square","stripe","trello","wix","xero","zapier","zoom"]);

  /** Other ids that are the same service as a bundled mark. */
  const ALIASES: Record<string, string> = { "github-account": "github" };

  let { id, name, size = 28 }: { id: string; name: string; size?: number } = $props();
  const mark = $derived(ALIASES[id] ?? id);
  const source = $derived(BUNDLED.has(mark) ? `/connector-logos/${mark}.svg` : undefined);
  let failed = $state<string | undefined>();
  const initial = $derived((name.trim()[0] ?? "?").toUpperCase());
</script>

<span class="connector-logo" data-connector={id} role="img" aria-label={`${name} logo`} style={`--logo-size:${size}px`}>
  {#if source && source !== failed}
    <img src={source} alt="" onerror={() => (failed = source)} />
  {:else}
    <span class="initial" aria-hidden="true">{initial}</span>
  {/if}
</span>

<style>
  .connector-logo { width: var(--logo-size); height: var(--logo-size); flex: 0 0 var(--logo-size); display: inline-grid; place-items: center; border-radius: var(--r-sm, 6px); border: 1px solid var(--border); background: var(--brand-white); overflow: hidden; }
  img { width: 64%; height: 64%; object-fit: contain; }
  .initial { font-weight: 600; font-size: calc(var(--logo-size) * 0.46); color: var(--text-2); line-height: 1; }
</style>
