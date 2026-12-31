<script lang="ts">
  import { BADGES } from "../badges";
  import type { BadgeVariant } from "../types";

  // `label` overrides the variant's default text (e.g. show the raw backend status
  // "running" on an `active` badge) while keeping the shape + tone cues.
  let { variant, label = null }: { variant: BadgeVariant; label?: string | null } = $props();
  const meta = $derived(BADGES[variant]);
</script>

<span class="badge {meta.tone}" title={meta.description}>
  <span class="badge-symbol" aria-hidden="true">{meta.symbol}</span>
  <span class="badge-label">{label ?? meta.label}</span>
</span>
