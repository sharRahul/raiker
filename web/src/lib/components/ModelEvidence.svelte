<!--
  Beside the model in Build: what this exact model has proved it can do.

  The label is the last recorded test, not a guess from the model's name.
  Opening it shows each fact with the evidence behind it and a button that runs
  the test on a temporary file. It informs and never blocks: a model that fails
  stays selected and stays usable for Chat.
-->
<script lang="ts">
  import { api } from "../api";
  import { failure } from "../errorCopy";
  import type { ModelCapabilityCheck } from "../generated/apiContract";
  import { relativeTime } from "../format";
  import { rememberCheckedReadiness } from "../modelReadiness.svelte";
  import { refreshModels } from "../models.svelte";
  import { evidenceFacts, evidenceSummary } from "../modelEvidence";

  let {
    profileId,
    model,
    disabled = false,
    inline = false,
    problemOnly = false,
  }: {
    profileId: string;
    model: string;
    disabled?: boolean;
    /** Inside another panel: its details open in place instead of floating. */
    inline?: boolean;
    /** Show nothing unless the last test found something this model cannot do. */
    problemOnly?: boolean;
  } = $props();

  let check = $state<ModelCapabilityCheck | null>(null);
  let testing = $state(false);
  let error = $state<string | null>(null);
  let request = 0;

  // Derived, so a refreshed model list with the same choice does not drop a running test.
  const chosenId = $derived(profileId);
  const chosenModel = $derived(model);

  $effect(() => {
    const [id, name] = [chosenId, chosenModel];
    const asked = ++request;
    check = null;
    error = null;
    testing = false;
    if (!id || !name) return;
    api
      .modelCapabilityCheck(id, name)
      .then((value) => { if (asked === request) check = value; })
      .catch(() => { /* No record is shown as not tested. */ });
  });

  async function test() {
    const asked = ++request;
    testing = true;
    error = null;
    try {
      const value = await api.runModelCapabilityCheck(profileId, model);
      if (asked === request) check = value;
      // The model just answered or did not, so the composer's readiness is asked
      // again too and the two never disagree beside each other.
      rememberCheckedReadiness(await api.checkModelReadiness(profileId, model).catch(() => null));
      await refreshModels();
    } catch (e) {
      if (asked === request) error = failure("The test did not run", "The model is still selected.", "Choose Test again.", e);
    } finally {
      if (asked === request) testing = false;
    }
  }

  const summary = $derived(evidenceSummary(check));

  // The panel floats over the composer, so it closes like the menus beside it.
  let details = $state<HTMLDetailsElement>();
  function onpointerdown(event: PointerEvent) {
    if (!inline && details?.open && !details.contains(event.target as Node)) details.open = false;
  }
  function onkeydown(event: KeyboardEvent) {
    if (inline || event.key !== "Escape" || !details?.open) return;
    event.stopPropagation();
    details.open = false;
    details.querySelector("summary")?.focus();
  }
</script>

<svelte:window {onpointerdown} />

{#if !problemOnly || summary.tone === "warn"}
<!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
<details class="evidence" class:inline data-testid={problemOnly ? "model-evidence-problem" : "model-evidence"} bind:this={details} {onkeydown}>
  <summary data-tone={summary.tone}>Model <span class={`badge tone-${testing ? "muted" : summary.tone === "neutral" ? "muted" : summary.tone}`}>{testing ? "Testing…" : summary.label}</span></summary>
  <div class="panel">
    <p>{summary.detail}</p>
    {#if check?.tested}
      <dl>
        {#each evidenceFacts(check) as fact (fact.label)}
          <dt>{fact.label}</dt><dd>{fact.value}</dd>
        {/each}
      </dl>
      {#if check.evidence.length > 0}
        <ul>{#each check.evidence as line (line)}<li>{line}</li>{/each}</ul>
      {/if}
      {#each check.advice as line (line)}<p class="note">{line}</p>{/each}
      {#if check.checked_at}<p class="note">Tested {relativeTime(check.checked_at)}.</p>{/if}
    {:else}
      <p class="note">The test asks the model to read a random value from a temporary file. It touches none of your files.</p>
    {/if}
    {#if error}<p class="note" role="alert">{error}</p>{/if}
    <div class="actions">
      <button type="button" class="btn btn-sm" disabled={disabled || testing} onclick={() => void test()}>
        {testing ? "Testing…" : check?.tested ? "Test again" : "Test this model"}
      </button>
      {#if summary.action}<a class="btn btn-ghost btn-sm" href={summary.action.href}>{summary.action.label}</a>{/if}
    </div>
  </div>
</details>
{/if}

<style>
  .evidence { position: relative; justify-self: start; width: fit-content; font-size: var(--text-xs); }
  summary { cursor: pointer; list-style: none; white-space: nowrap; line-height: 1.5rem; color: var(--text-3); padding: 0; border-radius: var(--r-sm); }
  summary::-webkit-details-marker { display: none; }
  summary:hover { background: var(--sunken); color: var(--text-1); }
  .panel { position: absolute; bottom: calc(100% + var(--space-2)); left: 0; z-index: var(--z-popover-panel); width: min(22rem, calc(100vw - 3rem)); max-height: 60vh; overflow: auto; padding: var(--space-3); border: 1px solid var(--border); border-radius: var(--r-md); background: var(--raised); color: var(--text-1); display: grid; gap: var(--space-2); }
  .inline { width: auto; }
  .inline .panel { position: static; width: auto; max-height: none; margin-top: var(--space-1); }
  p, ul, dl { margin: 0; }
  ul { padding-left: 1.1rem; color: var(--text-2); }
  dl { display: grid; grid-template-columns: max-content 1fr; gap: 0.2rem var(--space-3); }
  dt { color: var(--text-3); }
  dd { margin: 0; }
  .note { color: var(--text-3); }
  .actions { display: flex; flex-wrap: wrap; gap: var(--space-2); }
</style>
