<!--
  The same tasks as the list, in columns by where each one stands. It holds no
  state of its own and moves nothing: a task changes column when its run does.
-->
<script lang="ts">
  import type { TaskView } from "../generated/apiContract";
  import { taskDetailHref } from "../taskHistory";
  import { localDateTime, relativeTime } from "../format";
  import { taskPhase } from "../taskPhase";

  let { tasks, onopen }: { tasks: TaskView[]; onopen?: (task: TaskView) => void } = $props();

  const COLUMNS = [
    { id: "planned", label: "Planned", phases: ["not_started", "scheduled"] },
    { id: "running", label: "Running", phases: ["queued", "running"] },
    { id: "waiting", label: "Waiting", phases: ["waiting"] },
    { id: "finished", label: "Finished", phases: ["completed", "failed", "stopped"] },
  ];
  const LIMIT = 20;
  const STATE: Record<string, string> = { queued: "Due now", failed: "Failed", stopped: "Stopped" };
  const columns = $derived(
    COLUMNS.map((column) => ({ ...column, tasks: tasks.filter((task) => column.phases.includes(taskPhase(task))) })),
  );
</script>

<div class="board" role="group" aria-label="Task board">
  {#each columns as column (column.id)}
    <section aria-labelledby={`board-${column.id}`}>
      <h2 id={`board-${column.id}`}>{column.label} <span>{column.tasks.length}</span></h2>
      {#each column.tasks.slice(0, LIMIT) as task (task.task_id)}
        <a class="card" href={taskDetailHref(task.task_id)} onclick={() => onopen?.(task)}>
          <strong>{task.title}</strong>
          <small>
            {#if taskPhase(task) === "scheduled" && task.scheduled_at}Next run {localDateTime(new Date(task.scheduled_at), { dateStyle: "medium", timeStyle: "short" })}{:else}{#if STATE[taskPhase(task)]}{STATE[taskPhase(task)]} · {/if}{relativeTime(task.updated_at)}{/if}{#if (task.results_unseen ?? 0) > 0} · {task.results_unseen} new{/if}
          </small>
        </a>
      {:else}<p>Nothing here</p>{/each}
      {#if column.tasks.length > LIMIT}<p>{column.tasks.length - LIMIT} more in the list</p>{/if}
    </section>
  {/each}
</div>

<style>
  .board { display: grid; grid-template-columns: repeat(auto-fit, minmax(13rem, 1fr)); gap: var(--space-3); align-items: start; }
  section { display: grid; gap: var(--space-2); padding: var(--space-3); border-radius: var(--r-md); background: var(--sunken); min-width: 0; }
  h2 { margin: 0; font-size: var(--text-sm); }
  h2 span { color: var(--text-3); font-weight: 400; }
  .card { display: grid; gap: var(--space-1); padding: var(--space-3); text-decoration: none; color: var(--text-1); overflow-wrap: anywhere; }
  small, p { margin: 0; color: var(--text-3); font-size: var(--text-xs); }
</style>
