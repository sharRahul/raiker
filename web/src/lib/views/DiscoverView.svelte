<!--
  Connections › Discover — everything Raiker can add, in one place.

  Connectors sat under Advanced › MCP servers, skills beside them, personas in
  Settings and routine templates in Work, so finding out what Raiker could do
  meant already knowing where to look. This page lists what ships with the
  installed version. It fetches no outside catalogue, and nothing here grants
  anything: each entry opens the flow that already owns it, with that flow's own
  review and Permissions still deciding.
-->
<script lang="ts">
  import { onMount } from "svelte";
  import Icon from "../components/Icon.svelte";
  import McpDirectory from "../components/McpDirectory.svelte";
  import { api } from "../api";
  import type { SkillView } from "../apiTypes";
  import { failure } from "../errorCopy";
  import { DISCOVER_KINDS, discoverKindFromHash, type DiscoverKind } from "../nav";
  import { requestPersonaDraft } from "../personaHandoff";
  import { PERSONA_STARTERS } from "../personaStarters";
  import { SCHEDULE_TEMPLATES, requestTaskDraft, type ScheduleTemplate } from "../taskDrafts";

  const NAMES: Record<DiscoverKind, string> = {
    connectors: "Connectors",
    skills: "Skills",
    personas: "Personas",
    routines: "Routines",
  };

  let kind = $state<DiscoverKind>(discoverKindFromHash(window.location.hash));
  let skills = $state<SkillView[] | null>(null);
  let error = $state<string | null>(null);
  let busy = $state<string | null>(null);

  const shipped = $derived((skills ?? []).filter((skill) => skill.source === "builtin"));

  function choose(next: DiscoverKind) {
    kind = next;
    history.replaceState(history.state, "", `#/connections?tab=discover&kind=${next}`);
  }

  async function loadSkills() {
    try {
      skills = await api.skills();
      error = null;
    } catch (e) {
      error = failure("Skills could not be read", "None were changed.", "Choose Retry to read them again.", e);
    }
  }

  async function toggle(skill: SkillView) {
    busy = skill.skill_id;
    try {
      await api.setSkillActive(skill.skill_id, !skill.active);
      await loadSkills();
    } catch (e) {
      error = failure("The skill was not changed", "It may already have been.", "Choose Retry to read its state.", e);
    } finally {
      busy = null;
    }
  }

  function startPersona(starter: (typeof PERSONA_STARTERS)[number]) {
    requestPersonaDraft(starter);
    window.location.hash = "#/settings?tab=personalisation";
  }

  function startRoutine(template: ScheduleTemplate) {
    requestTaskDraft(template);
    window.location.hash = "#/work?tab=tasks";
  }

  onMount(() => {
    const read = () => (kind = discoverKindFromHash(window.location.hash));
    window.addEventListener("hashchange", read);
    void loadSkills();
    return () => window.removeEventListener("hashchange", read);
  });
</script>

<div class="segmented" role="group" aria-label="What to discover">
  {#each DISCOVER_KINDS as id (id)}
    <button type="button" class="segment" aria-pressed={kind === id} onclick={() => choose(id)}>{NAMES[id]}</button>
  {/each}
</div>

{#if kind === "connectors"}
  <McpDirectory />
{:else if kind === "skills"}
  <section aria-labelledby="discover-skills">
    <h2 id="discover-skills">Skills that come with Raiker</h2>
    <p class="intro">
      A skill is instructions Raiker follows for one kind of job. It grants no permission.
      <a href="#/connections?tab=advanced&kind=skills">Add your own or manage them all</a>
    </p>
    {#if error}
      <p class="notice notice-danger" role="alert">{error} <button type="button" class="btn btn-sm" onclick={loadSkills}>Retry</button></p>
    {/if}
    {#if skills === null}
      {#if !error}<p class="intro">Loading skills…</p>{/if}
    {:else if shipped.length === 0}
      <p class="intro">You have removed every skill that came with Raiker.</p>
    {:else}
      <ul class="grid">
        {#each shipped as skill (skill.skill_id)}
          <li class="card">
            <strong>{skill.name}</strong>
            <p class="desc">{skill.description}</p>
            <button
              type="button"
              class="btn btn-sm"
              disabled={busy !== null}
              aria-label={`${skill.active ? "Turn off" : "Turn on"} ${skill.name}`}
              onclick={() => toggle(skill)}
            >{skill.active ? "Turn off" : "Turn on"}</button>
          </li>
        {/each}
      </ul>
    {/if}
  </section>
{:else if kind === "personas"}
  <section aria-labelledby="discover-personas">
    <h2 id="discover-personas">Personas to start from</h2>
    <p class="intro">
      Type @ and a persona's name to have it answer. Each opens in Settings for you to edit; nothing is added until you save it.
    </p>
    <ul class="grid">
      {#each PERSONA_STARTERS as starter (starter.name)}
        <li class="card">
          <strong>{starter.label}</strong>
          <p class="desc">{starter.description}</p>
          <button type="button" class="btn btn-sm" aria-label={`Use ${starter.label}`} onclick={() => startPersona(starter)}>Use this</button>
        </li>
      {/each}
    </ul>
  </section>
{:else}
  <section aria-labelledby="discover-routines">
    <h2 id="discover-routines">Routines to start from</h2>
    <p class="intro">
      A routine is work Raiker repeats on a schedule. Each opens filled in for you to edit; nothing is scheduled until you create it.
    </p>
    <ul class="grid">
      {#each SCHEDULE_TEMPLATES as template (template.id)}
        <li class="card">
          <span class="title"><Icon name="clock" size="sm" /><strong>{template.label}</strong></span>
          <p class="desc">{template.detail}</p>
          <button type="button" class="btn btn-sm" aria-label={`Use ${template.label}`} onclick={() => startRoutine(template)}>Use this</button>
        </li>
      {/each}
    </ul>
  </section>
{/if}

<style>
  section { margin-top: var(--space-5); }
  h2 { font-size: var(--text-md); margin: 0 0 var(--space-2); }
  .intro { color: var(--text-2); font-size: var(--text-sm); }
  .grid { list-style: none; padding: 0; margin: var(--space-3) 0 0; display: grid; gap: var(--space-2); grid-template-columns: repeat(auto-fill, minmax(15rem, 1fr)); }
  .card { border: 1px solid var(--border); border-radius: var(--r-md); background: var(--surface); padding: var(--space-3); display: grid; gap: var(--space-2); grid-template-rows: auto 1fr auto; min-width: 0; }
  .card strong { overflow-wrap: anywhere; }
  .title { display: flex; gap: var(--space-2); align-items: center; }
  .desc { margin: 0; font-size: var(--text-sm); color: var(--text-2); }
  .card .btn { justify-self: start; }
</style>
