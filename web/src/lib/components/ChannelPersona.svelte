<!--
  Which persona a channel's turns answer as. It narrows those turns the way `@`
  narrows a typed one; it changes neither who may write nor what is allowed.
-->
<script lang="ts">
  import { api, ApiError } from "../api";
  import { failure } from "../errorCopy";
  import type { PersonaView } from "../generated/apiContract";

  let {
    pairingId,
    personaId = null,
    revision = null,
    onsaved,
  }: { pairingId: string; personaId?: string | null; revision?: string | null; onsaved?: () => void | Promise<void> } = $props();

  let personas = $state<PersonaView[]>([]);
  let busy = $state(false);
  let problem = $state<string | null>(null);
  $effect(() => { void api.personas().then((view) => { personas = view?.personas ?? []; }).catch(() => {}); });

  async function choose(value: string) {
    busy = true;
    problem = null;
    try {
      await api.setChannelPersona(pairingId, value || null, revision);
      await onsaved?.();
    } catch (error) {
      problem = error instanceof ApiError && error.reasonCode === "channel_conflict"
        ? "This channel changed in another tab. Refresh, then choose again."
        : failure("The persona was not saved", "The channel answers as before.", "Try again.", error);
    } finally {
      busy = false;
    }
  }
</script>

{#if personas.length > 0 || personaId}
  <label class="channel-persona">
    <span>Answer as</span>
    <select class="select" value={personaId ?? ""} disabled={busy} onchange={(event) => void choose(event.currentTarget.value)}>
      <option value="">Raiker, no persona</option>
      {#each personas as persona (persona.persona_id)}<option value={persona.persona_id}>@{persona.name}</option>{/each}
    </select>
    <small>Messages here are answered as this persona, with only the tools it keeps.</small>
  </label>
  {#if problem}<p role="alert">{problem}</p>{/if}
{/if}

<style>
  .channel-persona { display: grid; gap: var(--space-1); max-width: 24rem; margin-block: var(--space-3); font-weight: 600; font-size: var(--text-sm); }
  small, p { font-weight: 400; font-size: var(--text-xs); color: var(--text-3); margin: 0; }
</style>
