<!--
  ADR-0007 — a channel's bot token, pasted once and kept encrypted.

  The value goes one way. Nothing Raiker returns contains it, so a saved token
  shows as saved and can be replaced or removed, never read back. A token set in
  the host's environment wins and is changed there, so this offers no field.
-->
<script lang="ts">
  import type { ChannelProfile } from "../apiTypes";

  type Need = ChannelProfile["env_requirements"][number];
  let {
    need,
    label,
    busy,
    onsave,
    onremove,
  }: {
    need: Need;
    label: string;
    busy: boolean;
    onsave: (value: string) => Promise<boolean>;
    onremove: () => Promise<boolean>;
  } = $props();

  let value = $state("");
  let replacing = $state(false);
  const id = $derived(`channel-token-${need.name}`);

  async function save(event: SubmitEvent) {
    event.preventDefault();
    if (await onsave(value.trim())) {
      value = "";
      replacing = false;
    }
  }
</script>

{#if need.source === "environment"}
  <p class="note">Read from this host's environment. Change it there.</p>
{:else if need.source === "raiker" && !replacing}
  <div class="row">
    <button type="button" class="btn btn-sm" disabled={busy} onclick={() => (replacing = true)}>Replace token</button>
    <button type="button" class="btn btn-sm" disabled={busy} onclick={() => void onremove()}>Remove token</button>
  </div>
{:else}
  <form onsubmit={save}>
    <label class="field-label" for={id}>{label} bot token</label>
    <div class="row">
      <input {id} class="input" type="password" bind:value autocomplete="off" spellcheck="false" />
      <button class="btn btn-sm btn-primary" type="submit" disabled={busy || !value.trim()}>Save token</button>
      {#if replacing}
        <button type="button" class="btn btn-sm" onclick={() => { replacing = false; value = ""; }}>Cancel</button>
      {/if}
    </div>
    <p class="note">Kept encrypted on this computer and sent only to {label}.</p>
  </form>
{/if}

<style>
  form { display: grid; gap: var(--space-2); }
  .row { display: flex; flex-wrap: wrap; gap: var(--space-2); }
  .row .input { flex: 1 1 14rem; min-width: 0; }
  .note { margin: 0; color: var(--text-3); font-size: var(--text-sm); }
</style>
