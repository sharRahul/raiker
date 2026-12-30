<script lang="ts">
  /**
   * Which of a provider's models stay offered everywhere.
   *
   * These switches are the owner saying which models they actually work with;
   * the default is a separate decision, made by the button beside them.
   */
  import { api } from "../../api";
  import ProviderLogo from "../../components/ProviderLogo.svelte";
  import { chatCandidates, modelName } from "../../modelPresentation";
  import { chatModelsNewestFirst, modelHint, recommendedModels } from "../../recommendedModels";

  let {
    provider,
    profileId,
    catalogue,
    chosen,
    defaultModel = null,
    onuse,
    onsaved,
  }: {
    provider: string;
    profileId: string;
    /** What the provider published, in its own order. */
    catalogue: string[];
    /** The models currently kept available for this profile. */
    chosen: string[];
    /**
     * The model this provider currently answers with, so the row that is
     * already the default says so instead of offering to become it again.
     */
    defaultModel?: string | null;
    /**
     * Make one model this provider's default (BUG-264). Supplied by the setup
     * matrix, where this dialog replaced a dropdown: choosing *which* models are
     * kept and choosing *which one answers* were two controls asking about the
     * same list, and one of them was a `<select>` of four hundred entries.
     */
    onuse?: (model: string) => void;
    onsaved?: () => void;
  } = $props();

  let pending = $state<string[] | null>(null);
  let busy = $state(false);
  let failure = $state<string | null>(null);
  const selected = $derived(pending ?? chosen);

  /**
   * A search box, because a catalogue is not a short list (BUG-260). OpenRouter
   * publishes four hundred models and OpenAI a hundred and twenty; scrolling a
   * switch list that long to find one name is not choosing, it is hunting.
   */
  let query = $state("");

  // Opening a different provider's picker starts a new search (BUG-263). Two
  // ways it otherwise does not: the component is reused when only its props
  // change, and the browser restores a same-named field's value across a
  // navigation. Either leaves an owner looking at "53 of 424" for a provider
  // they have just opened, with a filter they did not type and cannot see the
  // origin of — which reads as the provider serving 53 models.
  let queryFor = $state<string | null>(null);
  $effect(() => {
    if (queryFor === profileId) return;
    queryFor = profileId;
    query = "";
    showAll = false;
  });

  // BUG-258 — a provider's catalogue includes endpoint families that cannot
  // answer a turn at all (embeddings, speech, images, moderation). They are not
  // choices on a screen asking where Raiker should think, and one of them being
  // *first* is what made the default an embedding model. A model already kept
  // available is always shown, whatever it is: the owner's own past choice
  // outranks this rule.
  //
  // Newest first, with dated snapshots and routing variants folded away
  // (recommendedModels.ts); falls back to the older rule for a catalogue the
  // new one leaves empty.
  const ranked = $derived.by(() => {
    const newest = chatModelsNewestFirst(catalogue);
    return newest.length > 0 ? newest : chatCandidates(catalogue);
  });
  const offered = $derived(
    Array.from(new Set([...ranked, ...selected.filter((m) => catalogue.includes(m))])),
  );
  /**
   * The short list shown first, as Hermes Agent's picker does: a few chat
   * models, newest first, with a fast one among them, plus the current
   * default. Everything else is one click away under "Show all".
   */
  const recommended = $derived.by(() => {
    const short = recommendedModels(catalogue);
    // The owner's own kept models belong in their short list too.
    for (const model of selected) if (catalogue.includes(model) && !short.includes(model)) short.push(model);
    if (defaultModel && catalogue.includes(defaultModel) && !short.includes(defaultModel)) short.unshift(defaultModel);
    return short;
  });
  let showAll = $state(false);
  const shortList = $derived(query.trim() === "" && !showAll && recommended.length > 0 && offered.length > recommended.length);
  const matches = $derived(
    query.trim() === ""
      ? offered
      : offered.filter((model) => {
          const needle = query.trim().toLowerCase();
          return (
            model.toLowerCase().includes(needle) ||
            modelName(model).toLowerCase().includes(needle)
          );
        }),
  );
  const hidden = $derived(catalogue.length - offered.length);

  async function toggle(model: string) {
    const next = selected.includes(model)
      ? selected.filter((item) => item !== model)
      : [...selected, model];
    pending = next;
    busy = true;
    failure = null;
    try {
      const result = await api.setAvailableModels(profileId, next);
      pending = result.models;
      onsaved?.();
    } catch {
      pending = null;
      failure = "That list could not be saved.";
    } finally {
      busy = false;
    }
  }
</script>

<fieldset class="available" disabled={busy}>
  <legend>{shortList ? "Recommended" : "Keep available"}</legend>
  {#if catalogue.length > 1}
    <input
      class="search"
      type="search"
      placeholder="Search models…"
      aria-label="Search models"
      autocomplete="off"
      bind:value={query}
    />
  {/if}
  {#if shortList}
    <div class="list recommended">
      {#each recommended as model, index (model)}
        <div class="row-wrap rec">
          {#if !onuse}
            <!-- The switches-only picker (Models › Select models…): the short
                 list turns a model on as the full list does. -->
            <label class="row">
              <input type="checkbox" value={model} checked={selected.includes(model)} onchange={() => void toggle(model)} />
              <span class="track" aria-hidden="true"><span class="knob"></span></span>
              <span class="mark" aria-hidden="true"><ProviderLogo {provider} {model} size={16} /></span>
              <span class="rec-text">
                <span class="name">{modelName(model)}</span>
                {#if index === 0}<span class="hint">Newest</span>{:else if modelHint(model)}<span class="hint">{modelHint(model)}</span>{/if}
              </span>
            </label>
          {:else}
          <span class="mark" aria-hidden="true"><ProviderLogo {provider} {model} size={16} /></span>
          <span class="rec-text">
            <span class="name">{modelName(model)}</span>
            {#if index === 0 && defaultModel !== model}<span class="hint">Newest</span>{:else if modelHint(model)}<span class="hint">{modelHint(model)}</span>{/if}
          </span>
          {/if}
          {#if onuse}
            {#if defaultModel === model}
              <span class="badge tone-accent">Default</span>
            {:else}
              <button type="button" class="use" class:primary={index === 0 && !defaultModel}
                aria-label={`Use ${modelName(model)}`} onclick={() => onuse?.(model)}>Use</button>
            {/if}
          {/if}
        </div>
      {/each}
    </div>
    <button type="button" class="show-all" onclick={() => (showAll = true)}>
      Show all {offered.length} chat models
    </button>
  {:else}
  <div class="list">
    {#each matches as model (model)}
      <div class="row-wrap">
        <label class="row">
          <input
            type="checkbox"
            value={model}
            checked={selected.includes(model)}
            onchange={() => void toggle(model)}
          />
          <span class="track" aria-hidden="true"><span class="knob"></span></span>
          <span class="mark" aria-hidden="true"><ProviderLogo {provider} {model} size={16} /></span>
          <span class="name">{modelName(model)}</span>
        </label>
        {#if onuse}
          {#if defaultModel === model}
            <span class="badge tone-accent">Default</span>
          {:else}
            <!-- Named for its model: a column of identical "Use" buttons leaves a
                 screen reader with nothing to tell them apart. -->
            <button
              type="button"
              class="use"
              aria-label={`Use ${modelName(model)}`}
              onclick={() => onuse?.(model)}>Use</button
            >
          {/if}
        {/if}
      </div>
    {/each}
  </div>
  {#if matches.length === 0}
    <p class="empty">No model matches “{query}”.</p>
  {/if}
  <p class="count">
    {matches.length} of {offered.length}{#if hidden > 0}{` · ${hidden} not chat model${hidden === 1 ? "" : "s"}`}{/if}
  </p>
  {/if}
  {#if failure}<p class="failure" role="alert">{failure}</p>{/if}
</fieldset>

<style>
  .available {
    margin: 0;
    padding: 0;
    border: 0;
    display: grid;
    gap: 0.3rem;
  }
  legend {
    padding: 0;
    color: var(--text-3);
    font-size: var(--text-2xs);
    font-weight: 750;
  }
  .search {
    min-height: 30px;
    padding: 0 0.5rem;
    border: 1px solid var(--border);
    border-radius: var(--r-sm);
    background: var(--surface);
    color: var(--text-1);
    font: inherit;
    font-size: var(--text-sm);
  }
  .list {
    display: grid;
    gap: 0.15rem;
    max-height: 11rem;
    overflow-y: auto;
  }
  .empty, .count { margin: 0; color: var(--text-3); font-size: var(--text-2xs); }
  /* Decorative: the row is named by its model. */
  .mark { display: inline-flex; flex: none; }
  .row-wrap { display: flex; align-items: center; gap: 0.4rem; }
  .row-wrap .row { flex: 1; min-width: 0; }
  .row-wrap .name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  /* Quiet until wanted: the switch is the primary act in this list, and a
     coloured button on every line would compete with all of them at once. */
  .use {
    flex: none;
    border: 1px solid var(--border);
    border-radius: var(--r-pill);
    padding: 0.1rem 0.5rem;
    background: var(--surface);
    color: var(--text-2);
    font: inherit;
    font-size: var(--text-2xs);
    cursor: pointer;
  }
  .use:hover { border-color: var(--accent-border); color: var(--accent); }
  .use.primary { background: var(--accent); border-color: var(--accent); color: var(--accent-contrast); }
  .recommended { max-height: none; gap: 0.25rem; }
  .rec { padding: 0.25rem 0.1rem; }
  .rec-text { flex: 1; min-width: 0; display: grid; }
  .rec-text .name { font-size: var(--text-sm); color: var(--text-1); }
  .hint { color: var(--text-3); font-size: var(--text-2xs); }
  .show-all {
    justify-self: start;
    border: 0;
    padding: 0.1rem 0;
    background: none;
    color: var(--accent);
    font: inherit;
    font-size: var(--text-xs);
    cursor: pointer;
  }
  .row {
    position: relative;
    display: flex;
    align-items: center;
    gap: 0.45rem;
    padding: 0.16rem 0.1rem;
    font-size: var(--text-xs);
    cursor: pointer;
  }
  /* Transparent rather than absent: the real control keeps the size of the
     switch it is drawn as, so it is a pointer target and an assertable element
     in its own right instead of a zero-by-zero box behind a picture.

     Typed, not a bare `input`. As a bare element selector this also hid the
     search box added above — 26px wide at zero opacity, present in the DOM and
     invisible on screen, which is exactly how it was reported: "there is no
     search in the pop-up windows yet". A rule that means "the switch's
     checkbox" has to say so. */
  input[type="checkbox"] {
    position: absolute;
    left: 0.1rem;
    opacity: 0;
    margin: 0;
    width: 1.65rem;
    height: 0.92rem;
    cursor: pointer;
  }
  .track {
    flex: 0 0 auto;
    width: 1.65rem;
    height: 0.92rem;
    border-radius: var(--r-pill);
    background: var(--sunken);
    border: 1px solid var(--neutral-border);
    display: inline-flex;
    align-items: center;
    padding: 0 0.1rem;
    transition: background 0.12s ease;
  }
  .knob {
    width: 0.62rem;
    height: 0.62rem;
    border-radius: 50%;
    background: var(--text-3);
    transition: transform 0.12s ease, background 0.12s ease;
  }
  input:checked + .track {
    background: var(--accent-soft);
    border-color: var(--accent-border);
  }
  input:checked + .track .knob {
    transform: translateX(0.68rem);
    background: var(--accent, var(--text-1));
  }
  input:focus-visible + .track {
    outline: 3px solid var(--focus-ring);
    outline-offset: 2px;
  }
  .name {
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .failure {
    margin: 0;
    color: var(--danger);
    font-size: var(--text-xs);
  }
</style>
