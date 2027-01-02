<script lang="ts">
  import { onMount } from "svelte";
  import { api, ApiError } from "../api";
  import type {
    CommandChunkView,
    CommandReceiptView,
    CommandRunView,
    ExecutionEnvironment,
  } from "../apiTypes";
  import { humanize } from "../format";
  import { boundaryLabel, posturaLine } from "../sandboxPosture";
  import Icon from "./Icon.svelte";
  import CredentialDeltaReview from "./CredentialDeltaReview.svelte";

  let {
    sessionId = null,
    visible = true,
    open = $bindable(false),
    fill = false,
  }: {
    sessionId?: string | null;
    visible?: boolean;
    /**
     * bindable so `/terminal` in the Build composer opens the same pane
     * the header toggle opens. The slash command is a shortcut to this control,
     * not a second terminal.
     */
    open?: boolean;
    /** Inside a panel with its own tab: no heading of its own, and it takes the whole height. */
    fill?: boolean;
  } = $props();
  let environment = $state<ExecutionEnvironment | null>(null);
  let runs = $state<CommandRunView[]>([]);
  let selectedId = $state<string | null>(null);
  let chunks = $state<CommandChunkView[]>([]);
  let receipt = $state<CommandReceiptView | null>(null);
  let busy = $state(false);
  let error = $state<string | null>(null);
  let timer: ReturnType<typeof setInterval> | null = null;
  let refreshRequest = 0;

  const selected = $derived(runs.find((run) => run.run_id === selectedId) ?? null);
  const terminal = $derived(
    selected !== null && ["succeeded", "failed", "timed_out", "cancelled", "contained", "lost"].includes(selected.state),
  );
  const output = $derived(chunks.map((chunk) => chunk.text).join(""));
  // A failed run has to lead somewhere. Without this the owner sees a red
  // state and no way to reach either the receipt or the decision that allowed
  // the command to run at all.
  const failed = $derived(
    selected !== null && ["failed", "timed_out", "contained", "lost"].includes(selected.state),
  );

  function reason(exc: unknown): string {
    if (exc instanceof ApiError) return humanize(exc.reasonCode ?? "command_request_failed");
    return exc instanceof Error ? exc.message : "The command request was not sent, so nothing ran. Try again.";
  }

  /**
   * What actually ran this command.
   *
   * Empty for a run recorded before the column was written, and empty is shown
   * as nothing rather than as a guess — a run whose backend was never recorded
   * genuinely does not know, and inventing "native" for it would put a claim on
   * screen the receipt could contradict.
   */
  function backendLabel(run: CommandRunView | null): string {
    return run === null || run.backend === "" ? "" : humanize(run.backend);
  }

  async function loadEnvironment() {
    try {
      const view = await api.executionEnvironments();
      environment = view.environments.find((item) => item.selected) ?? null;
    } catch { environment = null; }
  }

  async function refresh(targetSessionId: string | null = sessionId) {
    const request = ++refreshRequest;
    try {
      const view = await api.commandRuns(targetSessionId ?? "build_workspace");
      if (request !== refreshRequest) return;
      runs = view.runs;
      const nextSelectedId =
        selectedId !== null && runs.some((run) => run.run_id === selectedId)
          ? selectedId
          : (runs[0]?.run_id ?? null);
      selectedId = nextSelectedId;
      chunks = [];
      receipt = null;
      if (nextSelectedId !== null) {
        const outputView = await api.commandOutput(nextSelectedId, 0);
        if (request !== refreshRequest) return;
        chunks = outputView.chunks;
        const current = runs.find((run) => run.run_id === nextSelectedId);
        if (current?.receipt_digest) {
          const receiptView = await api.commandReceipt(nextSelectedId);
          if (request !== refreshRequest) return;
          receipt = receiptView.receipt;
        }
      }
      error = null;
    } catch (exc) { error = reason(exc); }
  }

  async function select(runId: string | null) {
    if (runId === null) return;
    chunks = [];
    receipt = null;
    try {
      const outputView = await api.commandOutput(runId, 0);
      chunks = outputView.chunks;
      const current = runs.find((run) => run.run_id === runId);
      if (current?.receipt_digest) receipt = (await api.commandReceipt(runId)).receipt;
      error = null;
    } catch (exc) { error = reason(exc); }
  }

  async function stop() {
    if (selectedId === null) return;
    busy = true;
    try { await api.stopCommand(selectedId); await refresh(); }
    catch (exc) { error = reason(exc); }
    finally { busy = false; }
  }

  function toggle(): void {
    open = !open;
  }

  /** Re-read only when a command was added or changed, so an open transcript stays still. */
  async function findNewRuns() {
    const target = sessionId;
    try {
      const view = await api.commandRuns(target ?? "build_workspace");
      if (target !== sessionId) return;
      const seen = (list: CommandRunView[]) => list.map((run) => `${run.run_id}:${run.state}`).join();
      if (seen(view.runs) !== seen(runs)) await refresh();
    } catch { /* The next look tries again. */ }
  }

  function statusLabel(run: CommandRunView | null): string {
    if (run === null) return "Idle";
    return humanize(run.state);
  }

  // Runs again when the pane opens, from its own heading or from Build's
  // toolbar, so a command that ran while it was closed is there.
  $effect(() => {
    void open;
    if (!visible) return;
    void loadEnvironment();
    void refresh(sessionId);
  });

  onMount(() => {
    if (fill) open = true;
    let idleTicks = 0;
    timer = setInterval(() => {
      if (!open || !visible) return;
      if (selected && !terminal) void refresh();
      else if (++idleTicks % 4 === 0) void findNewRuns();
    }, 800);
    return () => { if (timer !== null) clearInterval(timer); };
  });
</script>

<section class="command-pane" class:fill class:expanded={open} aria-label="Terminal">
  {#if !fill}
    <button class="pane-toggle" type="button" onclick={toggle} aria-expanded={open}>
      <Icon name="terminal" size="sm" />
      <span class="pane-heading">Terminal</span>
      <span class="chevron"><Icon name={open ? "chevron-down" : "chevron-right"} size="sm" /></span>
    </button>
  {/if}

  {#if open || fill}
    <div class="pane-body">
      <div class="status-row">
        <span class="status">
          {#if selected && !terminal}<span class="live-dot" aria-label="Command active"></span>{/if}
          {environment?.name ?? "Environment unavailable"} · {statusLabel(selected)}
        </span>
        {#if selected && !terminal}
          <button class="btn btn-sm" type="button" onclick={() => void stop()} disabled={busy}>
            <Icon name="stop" size="sm" /> Stop
          </button>
        {/if}
      </div>

      {#if runs.length > 1}
        <!-- The pane keeps the owner's selection across refreshes, which is
             right — a new command must not yank the transcript they are
             reading. It also means the newest run is not always the one on
             screen, so the session's runs have to be reachable. -->
        <select class="run-picker" aria-label="Command" bind:value={selectedId} onchange={() => void select(selectedId)}>
          {#each runs as run}
            <option value={run.run_id}>{run.safe_display} · {humanize(run.state)}{backendLabel(run) ? ` · ${backendLabel(run)}` : ""}</option>
          {/each}
        </select>
      {/if}

      <div class="output-shell" aria-live="polite">
        {#if selected}
          <div class="output-head">
            <span class="command">{selected.safe_display}</span>
            <span class="facts">
              <!-- The run names its own backend from the moment it
                   starts, so a command in flight already says where it is
                   running rather than waiting for its receipt to say so. -->
              {#if backendLabel(selected)}<b class="run-backend">{backendLabel(selected)}</b>{/if}{`${backendLabel(selected) ? " · " : ""}${selected.stdout_bytes + selected.stderr_bytes} bytes${selected.truncated ? " · truncated" : ""}`}
            </span>
          </div>
        {/if}
        <pre>{output || (selected ? `Command ${statusLabel(selected).toLowerCase()}…` : "When Raiker runs a command, its output appears here.")}</pre>
      </div>

      <details class="fold">
        <summary>About this terminal</summary>
        <p>Raiker runs commands here once you allow them. You cannot type in this terminal yourself.</p>
        <p>{boundaryLabel(environment)}</p>
        <p>{posturaLine(environment)}</p>
      </details>

      {#if receipt}
        <details class="fold">
          <summary>Immutable receipt <code>{receipt.digest.slice(0, 12)}</code></summary>
          <dl>
            <div><dt>Outcome</dt><dd>{humanize(receipt.state)}</dd></div>
            <div><dt>Exit</dt><dd>{receipt.exit_code ?? "—"}</dd></div>
            <div><dt>Isolation</dt><dd>{String(receipt.evidence.backend ?? "recorded")}</dd></div>
            <div><dt>Authority</dt><dd>{String(selected?.authority_kind ?? "unverified")}</dd></div>
            <div><dt>Completed</dt><dd>{receipt.completed_at}</dd></div>
          </dl>
        </details>
      {/if}
      {#if selected}
        <CredentialDeltaReview runId={selected.run_id} profileId={selected.profile_id} />
      {/if}
      {#if selected && failed}
        <p class="failure-nav" role="status">
          <Icon name="warning" size="sm" />
          <span>
            {humanize(selected.termination_reason ?? selected.state)}{selected.exit_code !== null ? ` · exit ${selected.exit_code}` : ""}
          </span>
          <a href="#/approvals">See what allowed it</a>
        </p>
      {/if}
      {#if error}<p class="pane-error" role="alert">{error}</p>{/if}
    </div>
  {/if}
</section>

<style>
  .command-pane { margin: 0 1.5rem .7rem; border: 1px solid var(--border); border-radius: var(--r-md); background: var(--surface); overflow: hidden; color: var(--text-2); font-size: var(--text-sm); }
  .command-pane.fill { display: flex; margin: 0; height: 100%; border: 0; border-radius: 0; }
  .pane-toggle { width: 100%; min-height: var(--control-min-h); display: flex; align-items: center; gap: var(--space-2); padding: 0 var(--space-3); border: 0; border-radius: 0; background: transparent; color: var(--text-1); font-size: var(--text-sm); text-align: left; cursor: pointer; }
  .pane-toggle:hover { background: var(--control-fill); }
  .pane-heading { flex: 1; font-weight: 500; }
  .chevron { display: grid; color: var(--text-3); }
  .pane-body { display: flex; flex: 1; flex-direction: column; gap: var(--space-3); min-width: 0; padding: var(--space-3); }
  .status-row { display: flex; align-items: center; justify-content: space-between; gap: var(--space-3); min-height: var(--control-min-h); }
  .status { display: flex; align-items: center; gap: var(--space-2); }
  .live-dot { flex: none; width: 7px; height: 7px; border-radius: 50%; background: var(--accent); }
  .run-picker { width: 100%; min-width: 0; text-overflow: ellipsis; }
  /* The output takes the room that is left; everything about it stays below. */
  .output-shell { display: flex; flex: 1 0 9rem; flex-direction: column; min-height: 9rem; overflow: hidden; border-radius: var(--r-md); background: var(--term-bg); color: var(--term-fg); color-scheme: dark; }
  .output-head { display: flex; flex-wrap: wrap; justify-content: space-between; gap: .1rem var(--space-3); padding: var(--space-2) var(--space-3); border-bottom: 1px solid var(--term-rule); color: var(--term-dim); font: var(--text-xs)/1.5 var(--font-mono); }
  .command { min-width: 0; color: var(--term-bright); overflow-wrap: anywhere; }
  .facts { white-space: nowrap; }
  .run-backend { font-weight: 500; }
  pre { flex: 1 1 0; min-height: 6rem; margin: 0; overflow: auto; padding: var(--space-3); white-space: pre-wrap; overflow-wrap: anywhere; font: var(--text-sm)/1.55 var(--font-mono); }
  .command-pane:not(.fill) pre { flex: none; max-height: 15rem; }
  .fold summary { cursor: pointer; }
  .fold code { color: var(--text-3); }
  .fold p { margin: var(--space-2) 0 0; }
  dl { display: grid; grid-template-columns: auto minmax(0, 1fr); gap: var(--space-1) var(--space-3); margin: var(--space-2) 0 0; }
  dl div { display: contents; }
  dt { color: var(--text-3); }
  dd { margin: 0; overflow-wrap: anywhere; }
  .pane-error { margin: 0; color: var(--danger); }
  .failure-nav { display: flex; align-items: center; gap: .45rem; flex-wrap: wrap; margin: 0; padding: var(--space-2) var(--space-3); border-radius: var(--r-md); background: var(--danger-soft); }
  .failure-nav a { margin-left: auto; color: var(--accent); }
</style>
