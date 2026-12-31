<script lang="ts">
  // STOP switch (top bar). Wired to the governed stop path: it requests that all
  // work in progress stop at the next safe boundary — NOT an instant force-kill.
  //
  // **Invariant, and it must not change.** The stop is reachable from every
  // page at every moment — the Security Philosophy's "instant stop" — even when
  // Raiker *believes* nothing is running: a stale belief must never become a
  // removed control. With nothing running it is a quiet ghost icon, still one
  // press away; with something running it is the red pill with the count, so a
  // permanent alarm does not become an alarm nobody reads. The dialog opens on a
  // count refreshed at that moment.
  //
  // **GEP-02 (owner decision, 2026-09-27).** "Stop" means stop *everything*
  // currently being performed — the answer being written in Chat, a Build turn,
  // a routine, a task, a running command — whether or not it leaves the
  // machine, including the turn the owner is watching, which is not a task. It
  // counts tasks the way every surface does (`isActiveTask` over
  // `GET /api/tasks`) and adds what
  // `GET /api/work-in-flight` reports — live turns and running commands — and
  // one press sends one `POST /api/stop-all`, which applies each kind of work's
  // own existing stop at its safe boundary.
  import { leaveSurface } from "../dialogMotion";
  import { onMount } from "svelte";
  import { failure } from "../errorCopy";
  import Icon from "./Icon.svelte";
  import { dialogKeyboard } from "../dialogKeyboard";
  import { api } from "../api";
  import { humanize } from "../format";
  import { isActiveTask } from "../statusMaps";
  import type { EventEntry, StopAllResult, TaskView } from "../apiTypes";

  type Phase = "checking" | "confirm" | "working" | "done" | "empty" | "error";
  type Counts = { tasks: number; turns: number; commands: number };

  const INTERRUPT_EVENT_TYPES = ["interrupt_received", "safe_boundary_reached", "task_cancelled"];
  /** How often the idle badge re-reads. The same cadence the work surfaces use. */
  const POLL_MS = 15_000;

  let open = $state(false);
  let phase = $state<Phase>("confirm");
  let counts = $state<Counts>({ tasks: 0, turns: 0, commands: 0 });
  let result = $state<StopAllResult | null>(null);
  let resultEvents = $state<EventEntry[]>([]);
  let errorText = $state<string | null>(null);
  // FIXED-1428 — the count alone was a number with nothing behind it: after a
  // finished answer the control read STOP 1 while Chat showed nothing running,
  // because the one active item was a background task. The dialog names each
  // task it would reach, so the owner can see what the 1 is before stopping it.
  let runningTasks = $state<Pick<TaskView, "task_id" | "title" | "status" | "surface">[]>([]);
  const activeCount = $derived(counts.tasks + counts.turns + counts.commands);
  const live = $derived(activeCount > 0);

  /** The status as a word an owner reads ("waiting for approval", not `awaiting_approval`). */
  function taskStatusWord(status: string): string {
    return status.replaceAll("_", " ");
  }

  function plural(n: number, one: string, many: string): string {
    return `${n} ${n === 1 ? one : many}`;
  }

  /** "2 tasks, 1 answer being written and 1 command" — only the kinds present. */
  function describe(c: Counts): string {
    const parts = [
      c.turns ? plural(c.turns, "answer being written", "answers being written") : "",
      c.tasks ? plural(c.tasks, "task", "tasks") : "",
      c.commands ? plural(c.commands, "command", "commands") : "",
    ].filter(Boolean);
    if (parts.length <= 1) return parts[0] ?? "";
    return `${parts.slice(0, -1).join(", ")} and ${parts[parts.length - 1]}`;
  }

  /** The active tasks, counted the way every other surface counts them. */
  async function activeTasks(): Promise<TaskView[]> {
    const tasks = await api.tasks();
    return tasks.filter((task) => isActiveTask(task.status));
  }

  /**
   * Tasks from the task list, turns and commands from the in-flight read. The
   * two reads fail separately: a failed in-flight read keeps the last known
   * turn and command counts rather than zeroing them, for the same reason a
   * failed task read keeps the task count.
   */
  async function readCounts(): Promise<Counts> {
    const [tasks, inFlight] = await Promise.allSettled([activeTasks(), api.workInFlight()]);
    if (tasks.status === "rejected") throw tasks.reason;
    const next: Counts = { ...counts, tasks: tasks.value.length };
    runningTasks = tasks.value.map(({ task_id, title, status, surface }) => ({ task_id, title, status, surface }));
    if (inFlight.status === "fulfilled") {
      next.turns = inFlight.value.turns;
      if (inFlight.value.commands !== null) next.commands = inFlight.value.commands;
    }
    return next;
  }

  async function refreshCount() {
    try {
      counts = await readCounts();
    } catch {
      // A failed read keeps the last known count. Blanking it would turn a
      // network hiccup into "nothing is running", which is the one thing this
      // control must never say wrongly.
    }
  }

  onMount(() => {
    void refreshCount();
    const timer = window.setInterval(() => void refreshCount(), POLL_MS);
    // A tab that was in the background may have been away for a long time; the
    // count it is showing is from before that.
    const onVisible = () => {
      if (document.visibilityState === "visible") void refreshCount();
    };
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", onVisible);
    };
  });

  async function show() {
    phase = "checking";
    result = null;
    resultEvents = [];
    errorText = null;
    open = true;
    try {
      counts = await readCounts();
      if (phase === "checking") phase = activeCount === 0 ? "empty" : "confirm";
    } catch (e) {
      if (phase !== "checking") return;
      errorText =
        failure("Raiker could not read what is running", "Nothing was stopped.", "Stop all still stops everything at the next safe boundary.", e);
      phase = "confirm";
    }
  }
  function close() {
    open = false;
  }

  async function confirmStop() {
    phase = "working";
    errorText = null;
    try {
      result = await api.stopAll();
      const sessions = [
        ...new Set([
          ...result.turns.map((t) => t.session_id),
          ...(await activeTasks().catch(() => [] as TaskView[])).map((t) => t.session_id),
        ]),
      ];
      resultEvents = await loadInterruptEvents(sessions);
      phase = "done";
      void refreshCount();
    } catch (e) {
      errorText =
        failure("Stop was not sent", "Running work has not been stopped.", "Press STOP again.", e);
      phase = "error";
    }
  }

  async function loadInterruptEvents(sessions: string[]): Promise<EventEntry[]> {
    const collected: EventEntry[] = [];
    for (const sessionId of sessions) {
      try {
        const evs = await api.events({ session_id: sessionId, limit: 50 });
        collected.push(...evs.filter((e) => INTERRUPT_EVENT_TYPES.includes(e.event_type)));
      } catch {
        // The stop already happened; a failed evidence read must not undo the
        // "done" the owner is owed.
      }
    }
    return collected;
  }
</script>

<!-- One control, two voices. The word and the colour are what a running queue
     earns; an idle one gets the icon, which is still the same button in the same
     place, one press from the same dialog. -->
<button
  type="button"
  class="stop-btn"
  class:live
  onclick={show}
  aria-haspopup="dialog"
  aria-label={live
    ? `Stop all work (${activeCount} active)`
    : "Stop all work (nothing is running)"}
  title={live ? `Stop ${describe(counts)}` : "Nothing is running"}
>
  <Icon name="stop" size="md" />
  {#if live}<span class="stop-label">STOP</span><span class="badge badge-count tone-solid">{activeCount}</span>{/if}
</button>
<!-- Polite, and outside the button, so a screen reader hears work starting
     without the button's own label being re-announced on every poll. -->
<span class="sr-only" role="status" aria-live="polite">
  {live ? `${activeCount} active` : ""}
</span>

{#if open}
  <div class="overlay modal-scrim" out:leaveSurface>
    <div
      class="modal modal-card"
      role="dialog"
      aria-modal="true"
      aria-labelledby="stop-title"
      tabindex="-1"
      use:dialogKeyboard={close}
    >
      <h2 id="stop-title">
        {phase === "empty" ? "Nothing is running" : "Stop all work in progress?"}
      </h2>

      {#if phase === "checking"}
        <p role="status">Reading what is running…</p>
      {:else if phase === "confirm"}
        <p>
          {#if activeCount > 0}
            This stops <strong>{describe(counts)}</strong> — every answer being written, task,
            routine and command, whether or not it reaches outside this machine — at the next
          {:else}
            This stops every answer being written, task, routine and command, whether or not it
            reaches outside this machine, at the next
          {/if}
          <strong>safe boundary</strong>. It is governed and audited — not a force-kill.
        </p>
        {#if runningTasks.length > 0}
          <ul class="reached" aria-label="Tasks this stops">
            {#each runningTasks.slice(0, 5) as task (task.task_id)}
              <li>
                <a href={`#/tasks?task=${encodeURIComponent(task.task_id)}`} onclick={close}>{task.title || "Untitled task"}</a>
                <span class="reached-status">{taskStatusWord(task.status)}</span>
              </li>
            {/each}
            {#if runningTasks.length > 5}
              <li class="reached-more"><a href="#/tasks" onclick={close}>and {runningTasks.length - 5} more in Tasks</a></li>
            {/if}
          </ul>
        {/if}
        {#if errorText}<p class="error-line" role="alert">{errorText}</p>{/if}
      {:else if phase === "working"}
        <p role="status">Requesting safe-boundary stop…</p>
      {:else if phase === "empty"}
        <!-- Reached from the count taken when this opened, so it costs the owner
             a press rather than a press plus a confirmation plus an interrupt. -->
        <p role="status">
          No answer is being written, and no task, routine or command is queued, running, paused
          or waiting for approval.
        </p>
        <div class="actions">
          <button type="button" class="btn" onclick={() => void show()}>Check again</button>
          <button type="button" class="btn" onclick={close}>Close</button>
        </div>
      {:else if phase === "done"}
        <p role="status" class="ok-line">
          {#if result}
            Stop applied at the safe boundary to {describe({
              tasks: result.tasks.length,
              turns: result.turns.length,
              commands: result.commands.length,
            }) || "nothing — it had already finished"}.
          {/if}
        </p>
        {#if result && result.failed.length > 0}
          <p role="alert" class="error-line">
            {plural(result.failed.length, "item", "items")} could not be stopped:
            {result.failed.map((f) => humanize(f.reason_code)).join(", ")}.
          </p>
        {/if}
        {#if resultEvents.length > 0}
          <ul class="events">
            {#each resultEvents as ev (ev.event_id)}
              <li><strong>{humanize(ev.event_type)}</strong> {ev.summary ?? ""}</li>
            {/each}
          </ul>
        {/if}
        <div class="actions">
          <button type="button" class="btn" onclick={close}>Close</button>
        </div>
      {:else}
        <p role="alert" class="error-line">{errorText}</p>
        <div class="actions">
          <button type="button" class="btn" onclick={close}>Close</button>
          <button type="button" class="btn btn-danger" onclick={confirmStop}>Retry</button>
        </div>
      {/if}
      {#if phase === "checking" || phase === "confirm"}
        <!-- The read can be slow exactly when someone wants to stop: neither
             leaving nor stopping waits for it, and the buttons do not move. -->
        <div class="actions">
          <button type="button" class="btn" onclick={close}>Cancel</button>
          <button type="button" class="btn btn-danger" onclick={confirmStop}>Stop all</button>
        </div>
      {/if}
    </div>
  </div>
{/if}

<style>
  /* Idle: the same button, drawn like every other icon control in the bar. */
  .stop-btn {
    display: inline-flex;
    align-items: center;
    gap: 0.4rem;
    font: inherit;
    font-size: var(--text-sm);
    font-weight: 700;
    letter-spacing: 0.04em;
    color: var(--text-2);
    background: transparent;
    border: 1px solid transparent;
    border-radius: var(--r-md);
    justify-content: center;
    min-width: 2.25rem;
    height: 2.25rem;
    padding: 0;
    cursor: pointer;
    transition:
      color var(--motion-fast) var(--ease),
      background var(--motion-fast) var(--ease),
      border-color var(--motion-fast) var(--ease);
  }
  .stop-btn:hover {
    color: var(--danger);
    border-color: var(--danger-border);
    background: var(--danger-soft);
  }
  /* Running: exactly what it always looked like, plus the number. */
  .stop-btn.live {
    color: var(--danger);
    background: var(--danger-soft);
    border-color: var(--danger-border);
    padding: 0 0.7rem;
  }
  .stop-btn.live:hover {
    border-color: var(--danger);
  }
  /* A phone, upright or a small one on its side: the word took the page title's
     room, so titles were cut, upright to a letter or two. STOP keeps its place, its red box and the
     count, worn on the corner like the bell's; its name still says it all. */
  @media (min-width: 40.01rem) and (max-width: 47.9rem) {
    .stop-btn.live { position: relative; width: 2.5rem; height: 2.5rem; padding: 0; }
    .stop-label { display: none; }
    .stop-btn.live .badge { position: absolute; top: -2px; right: -2px; }
  }
  /* Held upright, the bar carries four controls, so the word fits again. */
  @media (max-width: 40rem) {
    .stop-btn { min-width: 2.75rem; height: 2.75rem; }
    .stop-btn.live { height: 2.5rem; padding: 0 0.55rem; gap: 0.3rem; letter-spacing: 0; }
  }
  .reached { list-style: none; margin: 0 0 var(--space-3); padding: 0; display: grid; gap: 0.25rem;
    font-size: var(--text-sm); }
  .reached li { display: flex; justify-content: space-between; gap: var(--space-3); min-width: 0; }
  .reached a { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; min-width: 0; }
  .reached-status { color: var(--text-2); flex: none; }
  .overlay {
    position: fixed;
    inset: 0;
    background: var(--overlay);
    display: grid;
    place-items: center;
    z-index: var(--z-alert);
  }
  .modal {
    background: var(--raised);
    border: 1px solid var(--border-strong);
    border-radius: var(--r-md);
    box-shadow: var(--shadow-2);
    padding: var(--space-5);
    max-width: 30rem;
    width: calc(100% - 2rem);
  }
  .actions {
    display: flex;
    gap: 0.6rem;
    justify-content: flex-end;
    margin-top: var(--space-4);
  }
  .events {
    font-size: var(--text-sm);
    color: var(--text-2);
    padding-left: 1.1rem;
    margin: 0.4rem 0 0;
  }
  .ok-line {
    color: var(--ok);
  }
  .error-line {
    color: var(--danger);
  }
</style>
