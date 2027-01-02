<script lang="ts">
  import { failure } from "../errorCopy";
  import { onMount } from "svelte";
  import EmptyState from "../components/EmptyState.svelte";
  import ComputerSetup from "../components/ComputerSetup.svelte";
  import Icon from "../components/Icon.svelte";
  import IdentityChip from "../components/IdentityChip.svelte";
  import PageState from "../components/PageState.svelte";
  import ProviderLogo from "../components/ProviderLogo.svelte";
  import SubscriptionLimitStrip from "../components/SubscriptionLimitStrip.svelte";
  import { api, ApiError } from "../api";
  import type { AuditExportView, EventEntry, ProviderWeeklyUsage } from "../apiTypes";
  import { isRoutineEvent } from "../auditDigest";
  import { humanize, providerName, relativeTime, shortId } from "../format";

  let { sessionId = null }: { sessionId?: string | null } = $props();
  let events = $state<EventEntry[] | null>(null);
  /*
   * Every request resolves who is acting and records that it did, so a new
   * account's log is a wall of "Principal resolved". Those rows are hidden
   * unless asked for — a failed resolution is a different event and stays.
   */
  let showRoutine = $state(false);
  const routineCount = $derived((events ?? []).filter((ev) => isRoutineEvent(ev.event_type)).length);
  const shownEvents = $derived(
    showRoutine ? (events ?? []) : (events ?? []).filter((ev) => !isRoutineEvent(ev.event_type)),
  );
  let loadError = $state<string | null>(null);
  let eventRead = 0;
  let eventScope = "";

  // A connected subscription states how much of its own window is
  // left as part of a turn. Shown here because this is where an owner comes to
  // ask "what is going on right now", and hitting a limit mid-turn is exactly
  // the thing that page should have warned about. Only providers that actually
  // volunteered a reading appear; the rest are silent by design.
  let subscriptions = $state<ProviderWeeklyUsage[]>([]);

  async function loadSubscriptions() {
    try {
      const usage = await api.weeklyModelUsage(false);
      subscriptions = usage.providers.filter((row) => Boolean(row.subscription));
    } catch {
      // A usage read that fails costs this section and nothing else.
      subscriptions = [];
    }
  }

  /*
   * The timeline first, the raw forms one press away.
   *
   * Everyday audit questions arrive here already scoped: a task links to its
   * own events, an approval links to the turn that raised it. The page
   * nevertheless opened with a session-id box, an event-type box and a row
   * limit above the record — three controls phrased in the runtime's
   * vocabulary, in front of the answer the owner came for.
   *
   * They are not removed: a raw session id is exactly what a person verifying
   * an incident needs, and so is the export beside it. They share one
   * **Filters and export** toolbar now, and the one thing that must never be
   * behind a fold is *that a filter is on* — a filtered timeline read as the
   * whole record is the way this page could lie. That stays on screen, with the
   * control that clears it.
   */
  let sessionFilter = $state("");
  let typeFilter = $state("");
  let limit = $state("100");
  let loadedSessionId = $state<string | null | undefined>(undefined);
  let advancedOpen = $state(false);
  const scoped = $derived(sessionFilter.trim() !== "" || typeFilter.trim() !== "");

  async function clearScope() {
    sessionFilter = "";
    typeFilter = "";
    await load();
  }

  async function load() {
    const request = ++eventRead;
    const options = {
      session_id: sessionFilter.trim() || undefined,
      event_type: typeFilter.trim() || undefined,
      limit: Number(limit) || 100,
    };
    const scope = JSON.stringify(options);
    if (eventScope !== scope) events = null;
    eventScope = scope;
    loadError = null;
    try {
      const listed = await api.events(options);
      if (request === eventRead) events = listed;
    } catch (e) {
      if (request !== eventRead) return;
      loadError = failure("Activity could not be read", events === null ? "Nothing was changed." : "Showing the last successful read for this filter.", "Retry the audit log.", e);
    }
  }

  // ── The record, taken out of the product ─────────────────────
  // An audit trail that cannot leave is not usable as evidence in a review, an
  // incident write-up, or a second tool. Asking for an export is itself a
  // governed action and appears in the log it exported; what comes out carries
  // the same redaction this page does and covers this account only.
  let exports = $state<AuditExportView[] | null>(null);
  let exportBusy = $state(false);
  let exportError = $state<string | null>(null);

  async function loadExports() {
    try {
      exports = await api.auditExports();
    } catch {
      exports = [];
    }
  }

  async function createExport() {
    if (exportBusy) return;
    exportBusy = true;
    exportError = null;
    try {
      const result = await api.createAuditExport(sessionFilter.trim() || undefined);
      await loadExports();
      await api.downloadAuditExport(result.export_id);
    } catch (e) {
      exportError =
        e instanceof ApiError
          ? e.status === 409
            ? "Nothing in scope to export — adjust the session filter, or run a turn first."
            : failure("The audit log was not exported", "Nothing was written.", "Try again.", e)
          : failure("The audit log was not exported", "Nothing was written.", "Try again.", e);
    } finally {
      exportBusy = false;
    }
  }

  function toggleAdvanced() {
    advancedOpen = !advancedOpen;
    if (advancedOpen && exports === null) void loadExports();
  }

  function riskTone(risk: string | null): string {
    if (risk === "critical" || risk === "high") return "risk-high";
    if (risk === "medium") return "risk-med";
    return "risk-low";
  }

  $effect(() => {
    if (sessionId === loadedSessionId) return;
    loadedSessionId = sessionId;
    sessionFilter = sessionId ?? "";
    void load();
  });

  onMount(() => void loadSubscriptions());
</script>

<div class="head-row">
  <div class="head-actions">
    <button type="button" class="btn btn-ghost btn-sm icon-only" onclick={load} aria-label="Refresh events" title="Refresh events"><Icon name="refresh" size="sm" /></button>
    <button
      type="button"
      class="btn btn-ghost btn-sm"
      onclick={toggleAdvanced}
      aria-expanded={advancedOpen}
      aria-controls="activity-advanced"
    >
      <Icon name="search" size="sm" />
      Filters and export
    </button>
  </div>
</div>

{#if subscriptions.length > 0}
  <section class="subscriptions" aria-label="Subscription limits">
    {#each subscriptions as row (row.profile_id)}
      {#if row.subscription}
        <article class="subscription">
          <span class="mark"><ProviderLogo provider={row.provider} size={18} /></span>
          <SubscriptionLimitStrip limits={row.subscription} label={providerName(row.provider)} />
        </article>
      {/if}
    {/each}
  </section>
{/if}

<!-- The one thing that is never folded away. A filtered timeline read as the
     whole record is how this page could mislead, so the scope and the control
     that clears it stay on screen whatever the toolbar is doing. -->
{#if scoped}
  <p class="scope" role="status" data-testid="activity-scope">
    Showing part of the record:
    {#if sessionFilter.trim()}session <span class="mono">{shortId(sessionFilter.trim())}</span>{/if}
    {#if sessionFilter.trim() && typeFilter.trim()}, {/if}
    {#if typeFilter.trim()}type <strong>{typeFilter.trim()}</strong>{/if}.
    <button type="button" class="link" onclick={() => void clearScope()}>Show everything</button>
  </p>
{/if}

{#if advancedOpen}
  <div class="card export-card" id="activity-advanced">
    <h2>Filters</h2>
    <form
      class="filters"
      onsubmit={(e) => {
        e.preventDefault();
        void load();
      }}
    >
      <div>
        <label class="field-label" for="ev-session">Session id</label>
        <input id="ev-session" class="input mono" type="text" placeholder="sess_…" bind:value={sessionFilter} />
      </div>
      <div>
        <label class="field-label" for="ev-type">Event type</label>
        <input id="ev-type" class="input" type="text" placeholder="Filter by type…" bind:value={typeFilter} />
      </div>
      <div>
        <label class="field-label" for="ev-limit">Limit</label>
        <select id="ev-limit" class="select" bind:value={limit}>
          <option value="50">50</option>
          <option value="100">100</option>
          <option value="250">250</option>
          <option value="500">500</option>
        </select>
      </div>
      <button type="submit" class="btn btn-sm apply">Apply</button>
    </form>

    <ComputerSetup task="Export this record" name="Export this record">
    <h2>Export this record</h2>
    <p class="quiet">
      Your account only, redacted exactly as this page is. Each file carries a manifest hash over
      the event ids it covers, so a reader outside Raiker can verify it — and the export is itself
      written to this log.
      {#if sessionFilter.trim()}
        Scoped to session <span class="mono">{shortId(sessionFilter.trim())}</span>.
      {/if}
    </p>
    {#if exportError}
      <p class="notice notice-danger" role="alert">{exportError}</p>
    {/if}
    <button type="button" class="btn btn-primary btn-sm" onclick={createExport} disabled={exportBusy}>
      {exportBusy ? "Exporting…" : "Export and download"}
    </button>
    {#if exports && exports.length > 0}
      <ul class="export-list">
        {#each exports as ex (ex.export_id)}
          <li>
            <span class="mono">{shortId(ex.export_id)}</span>
            <span class="quiet">{ex.event_count} events · {relativeTime(ex.created_at)}</span>
            <span class="mono hash" title={ex.manifest_hash}>{ex.manifest_hash.slice(0, 12)}</span>
            <button
              type="button"
              class="btn btn-ghost btn-sm"
              onclick={() => api.downloadAuditExport(ex.export_id)}
            >
              Download
            </button>
          </li>
        {/each}
      </ul>
    {/if}
    </ComputerSetup>
  </div>
{/if}

{#if loadError}
  <PageState state="error" title="Couldn't load events" detail={loadError} />
  <button type="button" class="btn btn-sm" onclick={load}>Retry audit log</button>
{/if}
{#if events === null && !loadError}
  <PageState state="loading" title="Loading events…" />
{:else if shownEvents.length === 0 && !loadError}
  <div class="card">
    <EmptyState
      icon="activity"
      title={routineCount > 0 ? "Nothing to review yet" : "No events match"}
      body={routineCount > 0
        ? "Only routine sign-in checks so far. Changes, approvals and work will be listed here."
        : "Nothing in the governed record matches these filters."}
    />
    {#if routineCount > 0}
      <button type="button" class="btn btn-ghost btn-sm" onclick={() => (showRoutine = true)}>
        Show {routineCount} routine checks
      </button>
    {/if}
  </div>
{:else if shownEvents.length}
  {#if routineCount > 0}
    <p class="routine-toggle">
      <button type="button" class="btn btn-ghost btn-sm" onclick={() => (showRoutine = !showRoutine)}>
        {showRoutine ? `Hide ${routineCount} routine checks` : `Show ${routineCount} routine checks`}
      </button>
    </p>
  {/if}
  <!-- A table wider than the screen scrolls sideways; the region takes
       focus so a keyboard can scroll it too (axe scrollable-region-focusable). -->
  <!-- svelte-ignore a11y_no_noninteractive_tabindex -->
  <div class="card list-card" tabindex="0" role="region" aria-label="Events">
    <table class="table">
      <thead>
        <tr>
          <th>Type</th>
          <th>Actor</th>
          <th>Risk</th>
          <th>Summary</th>
          <th>Session / turn</th>
          <th>When</th>
        </tr>
      </thead>
      <tbody>
        {#each shownEvents as ev (ev.event_id)}
          <tr>
            <td class="type-cell" title={ev.event_type}>{ev.event_type === "principal_resolved" ? "Checked who is acting" : humanize(ev.event_type)}</td>
            <td class="actor">
              <span class="mono">{ev.actor}</span>
              {#if ev.machine_identity}<IdentityChip identity={ev.machine_identity} />{/if}
            </td>
            <td class="risk-cell" class:none={!ev.risk_level}>
              <span class={`risk ${riskTone(ev.risk_level)}`}>{ev.risk_level ?? "—"}</span>
            </td>
            <td class="summary-cell" class:none={!ev.summary}>{ev.summary ?? "—"}</td>
            <td class="mono ids">
              <span>{shortId(ev.session_id)}</span>{#if ev.turn_id}<span class="dot" aria-hidden="true">·</span><span>{shortId(ev.turn_id)}</span>{/if}
            </td>
            <td class="when" title={ev.timestamp}>{relativeTime(ev.timestamp)}</td>
          </tr>
        {/each}
      </tbody>
    </table>
  </div>
{/if}

<style>
  .ids .dot { margin: 0 0.35em; }
  .subscriptions {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(13rem, 1fr));
    gap: var(--space-3);
    margin-bottom: var(--space-3);
  }
  .subscription {
    display: flex;
    align-items: flex-start;
    gap: var(--space-2);
    padding: var(--space-3);
    border: 1px solid var(--border);
    border-radius: var(--r-md);
    background: var(--surface);
  }
  .subscription .mark { flex: none; display: inline-flex; }

  .head-actions {
    display: flex;
    gap: var(--space-2);
    flex-wrap: wrap;
  }
  .export-card {
    display: grid;
    gap: var(--space-3);
    justify-items: start;
    margin-bottom: var(--space-4);
  }
  .export-card h2 {
    margin: 0;
    font-size: var(--text-md);
  }
  .export-list {
    list-style: none;
    margin: 0;
    padding: 0;
    display: grid;
    gap: 0.3rem;
    width: 100%;
  }
  .export-list li {
    display: flex;
    align-items: center;
    gap: var(--space-3);
    flex-wrap: wrap;
    font-size: var(--text-sm);
  }
  .export-list .hash {
    color: var(--text-3);
  }
  .quiet {
    color: var(--text-3);
    font-size: var(--text-sm);
    margin: 0;
  }
  /* The summary is what a person reads, so it takes the slack. The type wraps
     inside its own column instead of running over the actor beside it, and the
     turn's identity sits under the actor it belongs to: a column of its own was
     mostly dashes. */
  .table td:last-child { white-space: nowrap; }
  .table .summary-cell { width: 45%; min-width: 16rem; }
  .actor { min-width: 7rem; }
  /* Under the name on every row, so the chips line up down the page. */
  .actor > .mono { display: block; }
  .filters {
    display: flex;
    align-items: flex-end;
    gap: var(--space-3);
    flex-wrap: wrap;
    margin-bottom: var(--space-4);
  }
  .apply {
    margin-bottom: 2px;
  }
  /* The scope strip. Never folded, because reading a filtered
     timeline as the whole record is the one way this page could mislead. */
  .scope {
    margin: 0 0 var(--space-3);
    color: var(--text-2);
    font-size: var(--text-sm);
  }
  .scope strong { color: var(--text-1); }
  .link {
    background: none; border: 0; padding: 0; font: inherit; font-weight: 500;
    color: var(--accent); cursor: pointer; text-decoration: underline;
  }
  .list-card {
    padding: var(--space-2) var(--space-3);
    overflow-x: auto;
  }
  /* 2026-12-14 sweep — one long event name made this column as wide as a
     phone screen, so the six columns beyond it gave no sign they were there. */
  .type-cell {
    min-width: 8rem;
    max-width: 12rem;
    overflow-wrap: anywhere;
  }
  .actor,
  .ids {
    font-size: var(--text-sm);
    color: var(--text-2);
    white-space: nowrap;
  }
  /* The turn goes under its session when the row is short of room, so When
     stays on screen. */
  @media (min-width: 60.01rem) and (max-width: 90rem) {
    .ids > span { display: block; }
    .ids > .dot { display: none; }
  }
  .risk {
    font-size: var(--text-xs);
    font-weight: 500;
    border-radius: var(--r-pill);
    padding: 0.05rem 0.5rem;
    border: 1px solid var(--neutral-border);
    background: var(--neutral-soft);
    color: var(--text-2);
  }
  .risk-high {
    border-color: var(--danger-border);
    background: var(--danger-soft);
    color: var(--danger);
  }
  .risk-med {
    border-color: var(--warn-border);
    background: var(--warn-soft);
    color: var(--warn);
  }
  /* Too narrow for six columns: each event is a short record, so the summary
     and the time are read without scrolling sideways. */
  @media (max-width: 60rem) {
    .table, .table tbody { display: block; }
    .table thead { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }
    .table tr { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-1) var(--space-3); padding: var(--space-3) 0; border-bottom: 1px solid var(--border); }
    .table tbody tr:last-child { border-bottom: 0; }
    .table td { padding: 0; border: 0; min-width: 0; }
    /* Wide enough that only the time fits beside it, so every record has the
       same lines whatever it holds. */
    .table .type-cell { flex: 1 0 calc(100% - 7rem); max-width: none; font-weight: 500; }
    .table .when { order: 1; color: var(--text-3); font-size: var(--text-sm); }
    .table .summary-cell { order: 2; flex: 1 0 100%; width: auto; overflow-wrap: anywhere; }
    .table .risk-cell { order: 3; }
    .table .actor { order: 4; white-space: normal; }
    .table .ids { order: 5; }
    .table .none { display: none; }
  }
</style>
