<script lang="ts">
  /**
   * Home's live list: what is running or waiting, who is doing it, and the one
   * control that moves it.
   *
   * It never approves anything itself. An approval is decided where its whole
   * detail is shown, so a waiting row links there; a compact row that offered
   * Approve would ask for a decision about something the owner cannot see.
   */
  import type { TaskView } from "../apiTypes";
  import type { LiveAgent } from "../liveAgents";
  import { cadenceLabel } from "../agentCadence";
  import { relativeFuture } from "../format";
  import { elapsedLabel } from "../runningTurn.svelte";
  import { haltAction, taskActionLabel } from "../taskPhase";
  import Badge from "./Badge.svelte";

  let { rows, busyTask, stoppingTurns, onstoptask, onstopturn }: {
    rows: readonly LiveAgent[];
    busyTask: string | null;
    stoppingTurns: readonly string[];
    onstoptask: (task: TaskView) => void;
    onstopturn: (row: LiveAgent) => void;
  } = $props();

  /** Home stays a page, not a monitor: the rest is one press away. */
  const SHOWN = 5;
  let all = $state(false);
  const shown = $derived(all ? rows : rows.slice(0, SHOWN));

  let now = $state(Date.now());
  const timed = $derived(shown.some((row) => row.since !== null));
  $effect(() => {
    if (!timed) return;
    now = Date.now();
    const timer = setInterval(() => (now = Date.now()), 1000);
    return () => clearInterval(timer);
  });
</script>

{#if rows.length > 0}
  <section class="board card" aria-labelledby="running-h" data-testid="live-agents">
    <div class="card-head">
      <h3 id="running-h">Running now</h3>
      <a href="#/observe?tab=work">Live board</a>
    </div>
    <ul>
      {#each shown as row, index (row.id)}
        <li>
          <div class="row-main">
            <a id={`live-agent-${index}`} class="row-title" href={row.href}>{row.title}</a>
            <span>{row.step}</span>
          </div>
          <div class="row-meta">
            <Badge variant={row.badge.variant} label={row.badge.label} />
            <span>{row.kind}{row.who ? ` · ${row.who}` : ""}</span>
            {#if row.since !== null}
              <span class="elapsed">{row.waiting ? "waiting" : "for"} {elapsedLabel(now - row.since)}</span>
            {/if}
            <!-- A repeating task is in this list only while a cycle runs, so its
                 cadence and next slot travel with it. -->
            {#if row.task?.recurrence}<span>{cadenceLabel(row.task.recurrence)}</span>{/if}
            {#if row.task?.recurrence && row.task.scheduled_at && Date.parse(row.task.scheduled_at) > now}
              <span>next cycle {relativeFuture(row.task.scheduled_at)}</span>
            {/if}
          </div>
          <div class="row-actions">
            {#if row.decision}
              <a class="btn btn-soft btn-sm" href={row.decision.href} aria-describedby={`live-agent-${index}`}>{row.decision.label}</a>
            {/if}
            {#if row.task && haltAction(row.task)}
              {@const task = row.task}
              {@const halt = haltAction(row.task) ?? "stop"}
              <button class="btn btn-ghost btn-sm" type="button" aria-describedby={`live-agent-${index}`}
                disabled={busyTask === task.task_id} onclick={() => onstoptask(task)}
                >{busyTask === task.task_id ? (halt === "cancel" ? "Cancelling…" : "Stopping…") : taskActionLabel(halt)}</button>
            {:else if row.turn}
              {@const stopping = stoppingTurns.includes(row.turn.turnId)}
              <button class="btn btn-ghost btn-sm" type="button" aria-describedby={`live-agent-${index}`}
                disabled={stopping} onclick={() => onstopturn(row)}>{stopping ? "Stopping…" : "Stop"}</button>
            {/if}
          </div>
        </li>
      {/each}
    </ul>
    {#if rows.length > SHOWN}
      <button type="button" class="btn btn-ghost btn-sm" aria-expanded={all} onclick={() => (all = !all)}
        >{all ? "Show fewer" : `Show all ${rows.length}`}</button>
    {/if}
  </section>
{/if}

<style>
  .board { border-radius: var(--r-lg); }
  .card-head { display: flex; align-items: center; min-height: 2rem; justify-content: space-between; gap: var(--space-3); }
  .card-head h3 { margin: 0; }
  .card-head a { font-size: var(--text-sm); }
  ul { list-style: none; margin: var(--space-3) 0 0; padding: 0; }
  /* The state sits under the title, so a long title and a long step keep the
     whole width whatever the state says. */
  li {
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto;
    align-items: center;
    gap: var(--space-2) var(--space-3);
    border-top: 1px solid var(--border);
    padding: var(--space-3) 0;
  }
  li:last-child { padding-bottom: 0; }
  .row-main { display: grid; gap: var(--space-1); min-width: 0; }
  .row-title { color: var(--text-1); font-weight: 500; text-decoration: none; overflow-wrap: anywhere; }
  .row-title:hover { text-decoration: underline; }
  .row-main span { color: var(--text-2); font-size: var(--text-sm); overflow-wrap: anywhere; }
  .row-meta { grid-column: 1; display: flex; align-items: center; flex-wrap: wrap; gap: var(--space-1) var(--space-2); color: var(--text-3); font-size: var(--text-xs); }
  .elapsed { font-variant-numeric: tabular-nums; }
  .row-actions { grid-column: 2; grid-row: 1 / span 2; display: flex; align-items: center; gap: var(--space-2); }
</style>
