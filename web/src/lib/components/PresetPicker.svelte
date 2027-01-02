<script lang="ts">
  /**
   * choose the project preset this conversation starts its next turns
   * with. A preset names a persona and/or a model; it grants no tool, and a
   * turn's own persona or model choice still wins. "Save current as preset"
   * stores the composer's model under a name, scoped to this project.
   */
  import { api } from "../api";
  import type { PresetView } from "../generated/apiContract";
  import { failure } from "../errorCopy";

  let {
    projectId,
    sessionId,
    currentPresetId = null,
    modelProfile = "",
    model = "",
  }: { projectId: string; sessionId: string | null; currentPresetId?: string | null; modelProfile?: string; model?: string } = $props();

  let presets = $state<PresetView[]>([]);
  // svelte-ignore state_referenced_locally
  let chosen = $state(currentPresetId ?? "");
  let naming = $state(false);
  let name = $state("");
  let notice = $state<string | null>(null);
  let problem = $state<string | null>(null);

  async function load(): Promise<void> {
    try { presets = (await api.presets(projectId)).presets; } catch { presets = []; }
  }
  $effect(() => { void projectId; void load(); });

  async function choose(): Promise<void> {
    notice = null; problem = null;
    if (sessionId === null) { notice = "Send a first message, then choose a preset."; return; }
    try {
      const set = await api.setSessionPreset(sessionId, chosen || null);
      notice = set.preset ? `Next turns use ${set.preset.name} (version ${set.preset.version}).` : "No preset: next turns use the composer's choices.";
    } catch (error) {
      problem = failure("The preset was not changed", "Next turns keep the previous one.", "Try again.", error);
    }
  }

  async function saveCurrent(event: SubmitEvent): Promise<void> {
    event.preventDefault();
    problem = null;
    try {
      const made = await api.createPreset(projectId, { name, model_profile: modelProfile || null, model: model || null });
      naming = false; name = "";
      await load();
      chosen = made.preset_id;
      await choose();
    } catch (error) {
      problem = failure("The preset was not saved", "Nothing was changed.", "Choose a model first, then try again.", error);
    }
  }
</script>

<!-- With nothing saved and nothing to save, the only choice would be None. -->
{#if presets.length > 0 || chosen || naming || notice || problem || (modelProfile && model)}
<div class="preset">
  <label>Preset
    <select bind:value={chosen} onchange={() => void choose()}>
      <option value="">None</option>
      {#each presets as preset (preset.preset_id)}<option value={preset.preset_id}>{preset.name}</option>{/each}
    </select>
  </label>
  {#if naming}
    <form onsubmit={saveCurrent}>
      <input bind:value={name} maxlength="80" required aria-label="Preset name" placeholder="Name" />
      <button type="submit" class="btn btn-soft btn-sm">Save</button>
    </form>
  {:else if modelProfile && model}
    <button type="button" class="btn btn-ghost btn-sm" onclick={() => (naming = true)}>Save current as preset</button>
  {/if}
  {#if notice}<span class="note" role="status">{notice}</span>{/if}
  {#if problem}<span class="problem" role="alert">{problem}</span>{/if}
</div>
{/if}

<style>
  .preset{display:flex;gap:var(--space-2);align-items:center;flex-wrap:wrap;font-size:var(--text-sm)}
  label{display:flex;gap:var(--space-1);align-items:center}
  form{display:flex;gap:var(--space-1)}
  .note{color:var(--text-2)}
  .problem{color:var(--danger);font-size:var(--text-xs)}
</style>
