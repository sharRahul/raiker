<script lang="ts">
  /**
   * Home's one-time offer of a morning brief. Sources first — the brief can
   * only draw what it can read — then the time. Yes saves one repeating task
   * that runs the shipped `morning-brief` skill; Not now hides the offer on
   * this device. Neither sends anything anywhere.
   */
  import { explain } from "../explain";
  import { onMount } from "svelte";
  import { api, ApiError } from "../api";
  import type { TaskCreateRequest } from "../generated/apiContract";
  import { newIdempotencyKey } from "../idempotency";
  import {
    BRIEF_ROLES,
    MCP_HREF,
    MORNING_BRIEF_DEFAULT_TIME,
    MORNING_BRIEF_OFFER_KEY,
    PLUGINS_HREF,
    briefLanguage,
    briefSources,
    connectHref,
    morningBriefRequest,
    type BriefRole,
    type MorningBriefCadence,
  } from "../morningBrief";

  let { onsaved }: { onsaved?: () => void } = $props();

  let sources = $state<Record<BriefRole["id"], string | null> | null>(null);
  let time = $state(MORNING_BRIEF_DEFAULT_TIME);
  let cadence = $state<MorningBriefCadence>("weekdays");
  let busy = $state(false);
  let error = $state("");
  let saved = $state(false);
  // A lost response may have saved the task. Retry the same body even if its
  // first scheduled instant has passed by the time the owner tries again.
  let attempt = $state.raw<{ key: string; body: TaskCreateRequest } | null>(null);
  const connectedCount = $derived(sources === null ? 0 : Object.values(sources).filter((s) => s !== null).length);

  onMount(() => {
    api.connections().then(
      (view) => (sources = briefSources(view.connectors ?? [])),
      () => (sources = { calendar: null, email: null, chat: null }),
    );
  });

  function remember(answer: string) {
    try {
      localStorage.setItem(MORNING_BRIEF_OFFER_KEY, answer);
    } catch {
      /* Private mode: the offer simply comes back next visit. */
    }
  }

  function notNow() {
    remember("dismissed");
    onsaved?.();
  }

  async function save() {
    if (busy || !time) return;
    busy = true;
    error = "";
    try {
      attempt ??= {
        key: newIdempotencyKey(),
        body: morningBriefRequest(time, cadence, Intl.DateTimeFormat().resolvedOptions().timeZone, briefLanguage(navigator.language || "en")),
      };
      await api.createTask(attempt.body, attempt.key);
      remember("saved");
      saved = true;
    } catch (err) {
      // Only a definite rejection lets the owner change the proposed schedule.
      if (err instanceof ApiError && [400, 401, 403, 422].includes(err.status)) attempt = null;
      error = attempt === null
        ? "The morning brief could not be saved. Check your settings and try again."
        : "Raiker could not confirm the schedule. Try again to finish setting up this brief.";
    } finally {
      busy = false;
    }
  }
</script>

<section class="board card brief-offer" aria-labelledby="brief-offer-h" data-testid="home-morning-brief">
  {#if saved}
    <p class="done" role="status" data-testid="home-morning-brief-saved">
      Morning brief set for {time}, {cadence === "weekdays" ? "weekdays" : "every day"}. Change it in <a href="#/tasks">Tasks</a>.
      <button type="button" class="btn btn-ghost btn-sm" onclick={() => onsaved?.()}>Close</button>
    </p>
  {:else}
    <div class="card-head">
      <h3 id="brief-offer-h">Start each day with a morning brief</h3>
    </div>
    <p use:explain class="lead">Raiker draws the shape of your day and what needs you, from the sources you connect. It only reads; it never replies or sends.</p>

    <h4>1. Connect what it should read</h4>
    <ul class="roles" aria-label="Sources for the morning brief">
      {#each BRIEF_ROLES as role (role.id)}
        {@const source = sources?.[role.id] ?? null}
        <li data-testid={`brief-role-${role.id}`}>
          <span class="role">{role.label}</span>
          {#if sources === null}
            <span class="state">Checking…</span>
          {:else if source !== null}
            <span class="state ok">{source} connected</span>
          {:else}
            <span class="sr-only">Not connected</span>
            <span class="links">
              {#each role.connectors as connector (connector.id)}
                <a class="btn btn-soft btn-sm" href={connector.href ?? connectHref(connector.id)}>Connect {connector.name}</a>
              {/each}
            </span>
          {/if}
        </li>
      {/each}
    </ul>
    <p use:explain class="more">For Google Calendar, Gmail or another source, add its official server from the <a href={MCP_HREF}>connector directory</a>, or a <a href={PLUGINS_HREF}>plugin</a> that can list events or search messages.</p>

    <h4>2. Choose when</h4>
    <div class="when">
      <label class="time">Time <input type="time" bind:value={time} disabled={busy || attempt !== null} /></label>
      <select class="select" aria-label="Morning brief days" bind:value={cadence} disabled={busy || attempt !== null}>
        <option value="weekdays">Weekdays</option>
        <option value="daily">Every day</option>
      </select>
    </div>
    {#if sources !== null && connectedCount === 0}
      <p use:explain class="note">Nothing is connected yet, so the brief will have little to show until you add a source.</p>
    {/if}
    {#if error}<p class="error" role="alert">{error}</p>{/if}
    <div class="actions">
      <button type="button" class="btn btn-ghost btn-sm" disabled={busy} onclick={notNow}>Not now</button>
      <button type="button" class="btn btn-primary btn-sm" disabled={busy || !time} onclick={() => void save()}>Set up morning brief</button>
    </div>
  {/if}
</section>

<style>
  .brief-offer { display: grid; gap: var(--space-3); border-radius: var(--r-lg); }
  .card-head h3 { margin: 0; }
  h4 { margin: var(--space-2) 0 0; font-size: var(--text-sm); color: var(--text-2); }
  .lead, .more, .note { margin: 0; color: var(--text-2); font-size: var(--text-sm); }
  .roles { list-style: none; margin: 0; padding: 0; display: grid; gap: var(--space-2); }
  .roles li { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-2) var(--space-3); }
  .role { font-weight: 500; min-width: 5rem; }
  .state { color: var(--text-3); font-size: var(--text-sm); }
  .state.ok { color: var(--text-2); }
  .links { display: flex; flex-wrap: wrap; gap: var(--space-2); }
  .when { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-3); }
  .time { display: flex; align-items: center; gap: var(--space-2); }
  .actions { display: flex; justify-content: flex-end; gap: var(--space-2); }
  .done { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-2); margin: 0; }
  .error { margin: 0; color: var(--danger); }
</style>
