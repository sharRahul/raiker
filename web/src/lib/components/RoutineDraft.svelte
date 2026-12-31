<script lang="ts">
  /**
   * 06 §1 — a routine saved switched off, for the owner to review.
   *
   * The instruction, first run and repeat are edited here and saved to the
   * draft itself, so reopening it shows the edits. "Check" asks the host's
   * doctor what would stop it; "Turn on" is refused by the host while the
   * schedule, model or destination is blocked, and the card then lists each
   * reason with where it is fixed. Nothing runs until it is turned on.
   *
   * 2026-12-30 — a draft rests as one row and opens to edit. Twelve drafts were
   * twelve open forms, five screens of them above the work itself.
   */
  import { api, ApiError } from "../api";
  import type { DoctorCheck, TaskView } from "../generated/apiContract";
  import { failure } from "../errorCopy";
  import { localDateTime } from "../format";

  let { task, onChanged }: { task: TaskView; onChanged?: (task: TaskView) => void } = $props();

  const REPEATS = [
    { id: "", label: "Once" },
    { id: "daily", label: "Every day" },
    { id: "weekdays", label: "Weekdays" },
    { id: "weekly", label: "Every week" },
    { id: "hourly", label: "Every hour" },
    { id: "custom", label: "Custom…" },
  ];
  const NAMED = new Set(REPEATS.map((option) => option.id));

  /** An ISO instant as the value a datetime-local input shows, in local time. */
  function localValue(iso: string | null | undefined): string {
    if (!iso) return "";
    const when = new Date(iso);
    if (Number.isNaN(when.getTime())) return "";
    const pad = (n: number) => String(n).padStart(2, "0");
    return `${when.getFullYear()}-${pad(when.getMonth() + 1)}-${pad(when.getDate())}T${pad(when.getHours())}:${pad(when.getMinutes())}`;
  }

  // svelte-ignore state_referenced_locally
  let title = $state(task.title);
  // svelte-ignore state_referenced_locally
  let instruction = $state(task.objective ?? "");
  // svelte-ignore state_referenced_locally
  let when = $state(localValue(task.scheduled_at));
  // svelte-ignore state_referenced_locally
  let repeat = $state(NAMED.has(task.recurrence ?? "") ? (task.recurrence ?? "") : "custom");
  // svelte-ignore state_referenced_locally
  let custom = $state(NAMED.has(task.recurrence ?? "") ? "" : (task.recurrence ?? ""));
  /** What is saved: a named cadence, or the custom `every:`/`cron:` text. */
  const recurrence = $derived(repeat === "custom" ? custom.trim() : repeat);
  let editing = $state(false);
  let busy = $state(false);
  let notice = $state<string | null>(null);
  let problem = $state<string | null>(null);
  let blocked = $state<DoctorCheck[]>([]);

  const dirty = $derived(
    title !== task.title ||
      instruction !== (task.objective ?? "") ||
      when !== localValue(task.scheduled_at) ||
      recurrence !== (task.recurrence ?? ""),
  );

  /** The saved schedule, in the words the form uses. */
  const schedule = $derived.by(() => {
    const cadence = REPEATS.find((option) => option.id === (task.recurrence ?? ""))?.label ?? task.recurrence;
    return task.scheduled_at ? `${cadence} · first run ${localDateTime(new Date(task.scheduled_at), { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })}` : cadence;
  });

  /** Close the form and drop what was not saved. */
  function cancel(): void {
    title = task.title;
    instruction = task.objective ?? "";
    when = localValue(task.scheduled_at);
    repeat = NAMED.has(task.recurrence ?? "") ? (task.recurrence ?? "") : "custom";
    custom = repeat === "custom" ? (task.recurrence ?? "") : "";
    problem = null;
    editing = false;
  }

  async function save(): Promise<TaskView | null> {
    if (!title.trim()) {
      problem = "A routine needs a name.";
      return null;
    }
    const updated = await api.updateTaskDraft(task.task_id, {
      title: title.trim(),
      description: instruction,
      scheduled_at: when ? new Date(when).toISOString() : null,
      recurrence: recurrence || null,
      timezone: Intl.DateTimeFormat().resolvedOptions().timeZone,
    });
    onChanged?.(updated);
    return updated;
  }

  async function onSave(event: SubmitEvent): Promise<void> {
    event.preventDefault();
    busy = true; problem = null; notice = null;
    try {
      if (await save()) { editing = false; notice = "Saved. It stays off until you turn it on."; }
    } catch (error) {
      problem = failure("The draft was not saved", "The last saved version is unchanged.", "Try again.", error);
    } finally { busy = false; }
  }

  async function check(): Promise<void> {
    const report = await api.taskDoctor(task.task_id);
    blocked = report.checks.filter((item) => item.state === "blocked");
    return;
  }

  async function onCheck(): Promise<void> {
    busy = true; problem = null; notice = null;
    try {
      if (dirty && !(await save())) return;
      await check();
      notice = blocked.length ? null : "Nothing on record would stop it. Turn it on when ready.";
    } catch (error) {
      problem = failure("The check did not run", "The draft is unchanged.", "Try again.", error);
    } finally { busy = false; }
  }

  async function activate(): Promise<void> {
    busy = true; problem = null; notice = null; blocked = [];
    try {
      if (dirty && !(await save())) return;
      const live = await api.activateTaskDraft(task.task_id);
      onChanged?.(live);
    } catch (error) {
      if (error instanceof ApiError && error.status === 409 && error.reasonCode?.startsWith("draft_blocked")) {
        try { await check(); } catch { /* the refusal below still stands */ }
        problem = blocked.length ? "Not turned on. Fix what is listed, then try again." : "Not turned on: its first run is in the past or unreadable. Choose a later time.";
      } else {
        problem = failure("The routine was not turned on", "It is still a draft and will not run.", "Try again.", error);
      }
    } finally { busy = false; }
  }
</script>

<!-- A named group and not a landmark: two drafts may share a title. -->
<div role="group" aria-label={`Draft routine ${task.title}`}>
<div class="summary">
  <div class="words">
    <h3>{task.title}</h3>
    <p>Off · {schedule}</p>
  </div>
  <div class="actions">
    <button type="button" class="btn btn-ghost btn-sm" aria-expanded={editing} disabled={busy} onclick={() => (editing ? cancel() : (editing = true))}>{editing ? "Cancel" : "Edit"}</button>
    <button type="button" class="btn btn-ghost btn-sm" disabled={busy} onclick={() => void onCheck()}>Check</button>
    <button type="button" class="btn btn-soft btn-sm" disabled={busy} onclick={() => void activate()}>Turn on</button>
  </div>
</div>
{#if editing}
<form class="draft" onsubmit={onSave}>
  <label>Name <input bind:value={title} maxlength="240" required /></label>
  <label>What it should do <textarea rows="3" bind:value={instruction}></textarea></label>
  <div class="row">
    <label>First run <input type="datetime-local" bind:value={when} /></label>
    <label>Repeat
      <select bind:value={repeat}>
        {#each REPEATS as option (option.id)}<option value={option.id}>{option.label}</option>{/each}
      </select>
    </label>
    {#if repeat === "custom"}
      <label>Schedule
        <input bind:value={custom} placeholder="every:30m or cron:0 9 * * 1-5" maxlength="120" />
      </label>
    {/if}
  </div>
  <div class="actions">
    <button type="submit" class="btn btn-soft btn-sm" disabled={busy || !dirty}>Save draft</button>
  </div>
</form>
{/if}
  {#if blocked.length}
    <ul class="blocked" aria-label="What stops it">
      {#each blocked as item (item.key)}
        <li><strong>{item.label}:</strong> {item.detail}{#if item.href} <a href={item.href}>Fix</a>{/if}</li>
      {/each}
    </ul>
  {/if}
  {#if notice}<p class="note" role="status">{notice}</p>{/if}
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
</div>

<style>
  .summary{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:var(--space-2) var(--space-3)}
  .words{min-width:0;flex:1 1 14rem}
  .words h3{margin:0;font-size:var(--text-base);overflow-wrap:anywhere}
  .words p{margin:.15rem 0 0;font-size:var(--text-sm);color:var(--text-2)}
  .draft{display:grid;gap:var(--space-2);margin-top:var(--space-3)}
  label{display:grid;gap:var(--space-1);font-size:var(--text-sm);color:var(--text-1)}
  .row{display:flex;gap:var(--space-3);flex-wrap:wrap}
  .actions{display:flex;gap:var(--space-2);flex-wrap:wrap}
  .blocked{margin:var(--space-2) 0 0;padding-left:var(--space-4);font-size:var(--text-sm);color:var(--text-1)}
  .note{margin:var(--space-2) 0 0;color:var(--text-2);font-size:var(--text-sm)}
  .problem{margin:var(--space-2) 0 0;color:var(--danger);font-size:var(--text-xs)}
</style>
