<!--
  Which toolset a channel's turns are limited to. It takes tools away from
  those turns; it changes neither who may write nor what is allowed.
-->
<script lang="ts">
  import { api, ApiError } from "../api";
  import { failure } from "../errorCopy";
  import type { ToolsetView } from "../generated/apiContract";

  let {
    pairingId,
    toolsetId = null,
    revision = null,
    onsaved,
  }: { pairingId: string; toolsetId?: string | null; revision?: string | null; onsaved?: () => void | Promise<void> } = $props();

  let toolsets = $state<ToolsetView[]>([]);
  let loaded = $state(false);
  let busy = $state(false);
  let problem = $state<string | null>(null);
  $effect(() => {
    void api.toolsets().then((view) => { toolsets = view?.toolsets ?? []; loaded = true; }).catch(() => {});
  });
  const chosen = $derived(toolsets.find((set) => set.toolset_id === toolsetId));
  const broken = $derived(loaded && toolsetId !== null && (chosen === undefined || chosen.problem !== null));

  async function choose(value: string) {
    busy = true;
    problem = null;
    try {
      await api.setChannelToolset(pairingId, value || null, revision);
      await onsaved?.();
    } catch (error) {
      problem = error instanceof ApiError && error.reasonCode === "channel_conflict"
        ? "This channel changed in another tab. Refresh, then choose again."
        : failure("The toolset was not saved", "The channel uses the tools it did before.", "Try again.", error);
    } finally {
      busy = false;
    }
  }
</script>

{#if toolsets.length > 0 || toolsetId}
  <label class="channel-toolset">
    <span>Tools it may use</span>
    <select class="select" value={toolsetId ?? ""} disabled={busy} onchange={(event) => void choose(event.currentTarget.value)}>
      <option value="">All tools you allow</option>
      {#if toolsetId && chosen === undefined}<option value={toolsetId}>{loaded ? "A removed toolset" : "Reading…"}</option>{/if}
      {#each toolsets as set (set.toolset_id)}<option value={set.toolset_id}>{set.name}</option>{/each}
    </select>
    <small>{broken
      ? "This toolset could not be read, so messages here get no optional tools."
      : "Messages here are answered with only these tools. Your permissions and approvals still apply."}</small>
  </label>
  {#if problem}<p role="alert">{problem}</p>{/if}
{/if}

<style>
  .channel-toolset { display: grid; gap: var(--space-1); max-width: 24rem; margin-block: var(--space-3); font-weight: 500; font-size: var(--text-sm); }
  small, p { font-weight: 400; font-size: var(--text-xs); color: var(--text-3); margin: 0; }
</style>
