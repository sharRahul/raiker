<script lang="ts">
  /**
   * The approval card ("Raiker Safety"), where the conversation parked.
   *
   * Drawn by the app from the approval record, never from a model's message,
   * and styled unlike any message: a model's text goes through the Markdown
   * renderer, which cannot produce this element or its `data-raiker-safety`
   * mark (see `Markdown.test.ts`). Answering here clears the same decision in
   * the top bar's count, the floating card and the Approvals queue, because
   * every one of them reads the same record and hears the same announcement.
   *
   * The card asks one plain question, shows the exact command, file or address
   * it is about, and answers it with the shared numbered list
   * (`DecisionChoices`). Everything else it knows is one press away under
   * Details. A critical action keeps its password-or-code ceremony, here in
   * the card.
   *
   * An approval nobody answered within the owner's time limit is
   * past deciding. The task did not proceed and does not proceed on its own;
   * the card says so and offers **Ask again**, which asks the same request
   * again as a new turn.
   *
   * Allowing a connector write does not send it at once: the
   * server holds it for ten seconds, and the card says *Sending in 10 s* with
   * **Undo** while it waits. Undo (or Stop on the conversation) takes it back
   * and nothing is sent.
   */
  import { repositoryChanged } from "../reasonCodes";
  import { onMount } from "svelte";
  import { api, ApiError, auth, getToken, setToken } from "../api";
  import type { ApprovalDetailView, ApprovalInfo } from "../apiTypes";
  import { publishApprovalResolved } from "../approvalResume";
  import { safetyRows } from "../approvalSafety";
  import {
    APPROVAL_TIMEOUT_ROUTE,
    approvalTimeoutLabel,
    approvalTimeoutMinutes,
  } from "../approvalTimeout";
  import { humanize } from "../format";
  import { contract } from "../generated/apiContract";
  import { HELD_SEND_SECONDS, holdsBeforeSending } from "../heldSend";
  import { shownInline } from "../inlineDecisions.svelte";
  import Icon from "./Icon.svelte";
  import DiffView from "./DiffView.svelte";
  import DecisionChoices from "./DecisionChoices.svelte";
  import { BACKGROUND_NOTE, approvalAsk, type DecideOptions } from "../approvalDecision";
  import { showToast } from "../toast.svelte";

  let {
    approval,
    sessionId = null,
    disabled = false,
    onDecided,
    onAskAgain,
    onExpired,
  }: {
    approval: ApprovalInfo;
    sessionId?: string | null;
    /** A turn is streaming, so nothing here may start another. */
    disabled?: boolean;
    /** The decision was recorded; `resumable` says whether a parked turn can continue. */
    onDecided?: (approved: boolean, resumable: boolean) => void;
    /** Ask the same request again, as a new turn. */
    onAskAgain?: () => void;
    /**
     * The approval expired with no decision, so the call it parked will not
     * run. Given the call's action id from the approval's own record, because a
     * reopened conversation's parked approval does not carry one.
     */
    onExpired?: (actionId: string) => void;
  } = $props();

  let detail = $state<ApprovalDetailView | null>(null);
  let sideEffect = $state<string | null>(null);
  let expired = $state(false);
  let timeLimit = $state<number | null>(null);
  let busy = $state(false);
  let failure = $state<string | null>(null);
  // Seconds left in a held send's undo window, while it is held.
  let holdLeft = $state<number | null>(null);
  let undoing = $state(false);
  let undone = $state(false);
  // What became of a rule kept with the decision.
  let ruleNote = $state<string | null>(null);
  // A held memory save can be edited before it is kept.
  const isMemory = $derived(approval.tool_name === "memory_write");
  const memoryText = $derived(String((approval.arguments as Record<string, unknown> | undefined)?.text ?? ""));
  let editing = $state(false);
  let editText = $state("");
  // The memory an approval just stored, so the pop-up can offer Undo.
  let savedMemoryId: string | null = null;
  // Where the reason for asking can be changed.
  const ruleHref = $derived(isMemory ? "#/memory" : "#/permissions");

  const critical = $derived(detail?.approval.critical ?? false);
  const settled = $derived(detail !== null && detail.approval.status !== "pending");
  // Only while it can still be decided here: an expired or critical card has
  // no Change to point at.
  const changeable = $derived(
    detail !== null &&
      !expired &&
      !detail.approval.critical &&
      detail.approval.status === "pending" &&
      (detail.preview_kind === "patch" || detail.preview_kind === "file_diff"),
  );
  const rows = $derived(
    safetyRows({
      toolTitle: humanize(approval.tool_name),
      message: approval.message ?? "",
      expectedEffect: approval.expected_effect ?? "",
      capability: detail?.approval.capability ?? null,
      sideEffect,
      reasons: approval.reasons ?? [],
      arguments: approval.arguments,
      changeable,
      outsideRepository: detail?.outside_repository ?? [],
      repositoryFolder: detail?.repository_folder ?? null,
    }),
  );
  const ask = $derived(approvalAsk(approval.tool_name, detail?.arguments ?? approval.arguments));
  // Said in the open: why it asks, whether it can be undone, and a file that
  // is not where this turn works. The rest is under Details.
  const why = $derived(rows.find((row) => row.key === "why"));
  const undo = $derived(rows.find((row) => row.key === "undo"));
  const folder = $derived(rows.find((row) => row.key === "folder"));
  const background = $derived((detail?.arguments ?? approval.arguments)?.background === true);
  const folded = $derived(rows.filter((row) => !["why", "undo", "folder"].includes(row.key)));
  /**
   * A file change can be edited here before it is applied. The owner's version
   * replaces Raiker's (the original is declined and recorded), and saving it
   * is the approval of that version.
   */
  const fileEdit = $derived.by<{ kind: "patch" | "text"; value: string } | null>(() => {
    if (!changeable || detail === null) return null;
    const args = detail.arguments ?? {};
    if (approval.tool_name === "apply_patch" && typeof args.patch === "string") return { kind: "patch", value: args.patch };
    if (approval.tool_name === "write_file" && typeof args.text === "string") return { kind: "text", value: args.text };
    return null;
  });
  const editable = $derived(isMemory || fileEdit !== null);

  async function saveEditedFile() {
    if (fileEdit === null || busy || disabled) return;
    if (editText === fileEdit.value) { void decide(true); editing = false; return; }
    busy = true;
    failure = null;
    try {
      const replaced = await api.replaceApproval(approval.approval_id, {
        ...(fileEdit.kind === "patch" ? { patch: editText } : { text: editText }),
        reason: "Edited by the owner in the conversation.",
      });
      await api.resolveApproval(replaced.replacement_approval_id, {
        approve: true,
        reason: "the owner's own edited version, approved in the conversation",
      });
      editing = false;
      publishApprovalResolved({ approvalId: approval.approval_id, sessionId, turnId: null, approved: true });
      showToast("Your version was applied", "success");
      onDecided?.(true, true);
    } catch (error) {
      failure = error instanceof ApiError && error.reasonCode === "replacement_unchanged"
        ? "That is the same as Raiker's version. Say yes to it instead."
        : "Your version was not applied. Check Approvals for a waiting copy before trying again.";
    } finally {
      busy = false;
    }
  }

  // A critical action is decided here too, after your password or a code.
  let criticalChoice = $state<"approve" | "deny" | null>(null);
  let criticalReason = $state("");
  let criticalPassword = $state("");
  let criticalCode = $state("");
  let criticalError = $state<string | null>(null);

  async function decideCritical() {
    if (criticalChoice === null || busy || criticalReason.trim() === "") return;
    if (criticalPassword.trim() === "" && criticalCode.trim() === "") return;
    busy = true;
    criticalError = null;
    const control = getToken();
    let elevated = false;
    try {
      const { token } = await auth.elevate(criticalPassword.trim() || undefined, criticalCode.trim() || undefined);
      setToken(token);
      elevated = true;
      const approve = criticalChoice === "approve";
      const result = await api.resolveCriticalApproval(approval.approval_id, { approve, reason: criticalReason.trim() });
      criticalChoice = null;
      publishApprovalResolved({ approvalId: approval.approval_id, sessionId, turnId: null, approved: approve });
      showToast(approve ? (result.executes_action ? "Done. The critical action ran." : "Approved.") : "Declined.", "success");
      onDecided?.(approve, true);
    } catch {
      criticalError = elevated
        ? "Your identity was confirmed, so the decision may have been recorded. Check Approvals before deciding again."
        : "Your password or code was not accepted. Nothing was decided.";
    } finally {
      setToken(control);
      criticalPassword = "";
      criticalCode = "";
      busy = false;
    }
  }

  async function readTimeLimit() {
    try {
      timeLimit = approvalTimeoutMinutes((await api.settings()).settings);
    } catch {
      timeLimit = null;
    }
  }

  onMount(() => {
    void (async () => {
      try {
        detail = await api.approval(approval.approval_id);
      } catch {
        // The card still says what the proposal names; the decision is checked
        // again by the server when it is made.
        return;
      }
      expired = detail.approval.is_expired || detail.approval.status === "expired";
      if (expired) {
        void readTimeLimit();
        onExpired?.(detail.approval.action_id || approval.action_id);
      }
      try {
        sideEffect = (await api.capabilityGate(detail.approval.capability)).side_effect || null;
      } catch {
        sideEffect = null;
      }
    })();
  });

  async function decide(approve: boolean, options: DecideOptions = {}): Promise<boolean> {
    if (busy || disabled) return false;
    busy = true;
    failure = null;
    let ticker: ReturnType<typeof setInterval> | null = null;
    if (approve && holdsBeforeSending(approval.tool_name)) {
      holdLeft = HELD_SEND_SECONDS;
      ticker = setInterval(() => {
        holdLeft = holdLeft === null ? null : Math.max(0, holdLeft - 1);
      }, 1000);
    }
    try {
      const result = await api.resolveApproval(approval.approval_id, {
        approve,
        reason: approve ? "allowed once in the conversation" : "declined in the conversation",
        ...(options.feedback ? { feedback: options.feedback } : {}),
      });
      undone = result.status === "undone";
      const stored = (result.execution as { memory_id?: string } | undefined)?.memory_id;
      savedMemoryId = approve && typeof stored === "string" ? stored : null;
      await options.kept?.();
      publishApprovalResolved({
        approvalId: result.approval_id,
        sessionId: result.resume?.session_id ?? sessionId,
        turnId: result.resume?.turn_id ?? null,
        approved: approve,
      });
      onDecided?.(approve, result.resume?.resumable ?? false);
      return true;
    } catch (error) {
      if (error instanceof ApiError && error.decided) {
        // The yes was recorded and the action ran once and failed. The turn is
        // told what went wrong; the answer, and any rule with it, still stands.
        const { sessionId: resumed, turnId, resumable } = error.decided;
        await options.kept?.();
        publishApprovalResolved({ approvalId: approval.approval_id, sessionId: resumed ?? sessionId, turnId, approved: true });
        onDecided?.(true, resumable);
        return true;
      }
      if (error instanceof ApiError && error.reasonCode === "approval_expired") {
        expired = true;
        void readTimeLimit();
        onExpired?.(detail?.approval.action_id || approval.action_id);
      } else if (error instanceof ApiError && error.reasonCode === "approval_repository_changed") {
        failure = `${repositoryChanged.plain} ${repositoryChanged.remediation}`;
      } else if (error instanceof ApiError && error.reasonCode === "approval_already_resolved") {
        failure = "This was already decided somewhere else. The conversation continues from that decision.";
      } else {
        failure = "That decision was not recorded. Nothing ran. Try again, or decide in Approvals.";
      }
    } finally {
      if (ticker !== null) clearInterval(ticker);
      holdLeft = null;
      busy = false;
    }
    return false;
  }

  /** Save a held memory, then offer Undo in the pop-up. */
  async function saveMemory(text: string | null = null): Promise<boolean> {
    const saved = await decide(true);
    if (!saved || savedMemoryId === null) return saved;
    const id = savedMemoryId;
    if (text !== null && text.trim() !== "" && text.trim() !== memoryText.trim()) {
      try {
        await api.editMemory(id, text.trim());
      } catch {
        showToast("Saved, but the edit was not applied. Edit it in Memory.", "error");
        return true;
      }
    }
    editing = false;
    showToast("Saved to memory", "success", {
      label: "Undo",
      run: async () => {
        try {
          await api.forgetMemory(id);
          showToast("Not kept: removed from memory");
        } catch {
          showToast("Could not undo. Remove it in Memory.", "error");
        }
      },
    });
    return true;
  }

  function startEditing() {
    editText = isMemory ? memoryText : (fileEdit?.value ?? "");
    editing = true;
  }

  async function undoSend() {
    if (undoing) return;
    undoing = true;
    try {
      await contract.undoHeldSend(approval.approval_id);
    } catch {
      // Too late: the window closed and it was sent. The decision's own answer
      // says so when it arrives; nothing to add here.
    } finally {
      undoing = false;
    }
  }
</script>

<section
  class="safety-card"
  class:expired
  data-raiker-safety="approval"
  data-decision-waiting
  aria-label="Raiker Safety"
  use:shownInline={approval.approval_id}
>
  <header>
    <Icon name="shield" size="sm" />
    <strong class="brand">Raiker Safety</strong>
    {#if (approval.queue_total ?? 1) > 1}
      <span class="batch">Decision {approval.queue_position} of {approval.queue_total}</span>
    {/if}
    {#if expired}
      <span class="status" role="status">Not done: no decision</span>
    {:else if holdLeft !== null}
      <span class="status sending" role="status" aria-live="polite">Sending in {holdLeft} s</span>
    {:else if undone}
      <span class="status" role="status">Not sent: you took it back</span>
    {:else if settled}
      <span class="status" role="status">Decided</span>
    {:else}
      <span class="status" role="status" aria-live="polite">Waiting for your decision</span>
    {/if}
  </header>

  <p class="ask">{ask.question}</p>
  {#if ask.subject !== null && !(detail?.diff && !expired && ask.subject === detail.diff_path)}
    <pre class="subject" class:prose={ask.prose} data-testid="safety-subject">{ask.subject}</pre>
  {/if}
  {#if background}
    <p class="note" data-testid="safety-background">{BACKGROUND_NOTE}</p>
  {/if}
  {#if folder}
    <p class="mismatch" data-testid="safety-folder"><strong>{folder.label}.</strong> {folder.value}</p>
  {/if}

  {#if detail?.diff && (detail.preview_kind === "file_diff" || detail.preview_kind === "patch") && !expired}
    <!-- The card said it writes "this exact change"
         while the change itself was a page away. It is shown here, collapsed
         and read-only; narrowing hunks still happens in Approvals. -->
    <div class="inline-diff" data-testid="safety-diff">
      <DiffView diff={detail.diff} path={detail.diff_path} open={detail.diff.split("\n").length <= 16} />
    </div>
  {/if}

  {#if why || undo}
    <p class="note">
      {#if why}<span data-testid="safety-why">{why.value}</span>
        {#if !settled && !expired}<a class="rule-link" href={ruleHref}>Change this rule</a>{/if}
      {/if}
      {#if undo}<span class="undo" data-testid="safety-undo">{undo.value}</span>{/if}
    </p>
  {/if}
  <details class="details" open={ask.subject === null}>
    <summary>Details</summary>
    <dl class="rows">
      {#each folded as row (row.key)}
        <div data-testid={`safety-${row.key}`}><dt>{row.label}</dt><dd>{row.value}</dd></div>
      {/each}
    </dl>
  </details>

  {#if expired}
    <p class="note">
      Nobody answered within {timeLimit === null ? "the time limit" : approvalTimeoutLabel(timeLimit)}, so
      nothing ran and the task stopped here.
      <a href={APPROVAL_TIMEOUT_ROUTE}>Change the time limit</a>
    </p>
    {#if onAskAgain}
      <div class="actions">
        <button type="button" class="btn btn-primary btn-sm" {disabled} onclick={() => onAskAgain?.()}>
          Ask again
        </button>
      </div>
    {/if}
  {:else if critical && !settled}
    {#if criticalChoice === null}
      <p class="note">This is a critical action. Confirm it is you with your password or a code.</p>
      <div class="actions">
        <button type="button" class="btn btn-ghost btn-sm" disabled={busy || disabled} onclick={() => (criticalChoice = "deny")}>Decline…</button>
        <button type="button" class="btn btn-primary btn-sm" disabled={busy || disabled} onclick={() => (criticalChoice = "approve")}>Approve…</button>
      </div>
    {:else}
      <form class="critical-form" onsubmit={(event) => { event.preventDefault(); void decideCritical(); }}>
        <label class="note" for={`crit-reason-${approval.approval_id}`}>Why are you {criticalChoice === "approve" ? "approving" : "declining"} this?</label>
        <input id={`crit-reason-${approval.approval_id}`} class="input" bind:value={criticalReason} autocomplete="off" />
        <label class="note" for={`crit-pass-${approval.approval_id}`}>Password</label>
        <input id={`crit-pass-${approval.approval_id}`} class="input" type="password" bind:value={criticalPassword} autocomplete="current-password" />
        <label class="note" for={`crit-code-${approval.approval_id}`}>Or a code from your authenticator</label>
        <input id={`crit-code-${approval.approval_id}`} class="input" inputmode="numeric" bind:value={criticalCode} autocomplete="one-time-code" />
        {#if criticalError}<p class="note failure" role="alert">{criticalError}</p>{/if}
        <div class="actions">
          <button type="button" class="btn btn-ghost btn-sm" onclick={() => (criticalChoice = null)}>Cancel</button>
          <button type="submit" class="btn btn-sm" class:btn-primary={criticalChoice === "approve"} class:btn-danger={criticalChoice === "deny"}
            disabled={busy || criticalReason.trim() === "" || (criticalPassword.trim() === "" && criticalCode.trim() === "")}>
            {criticalChoice === "approve" ? "Confirm and approve" : "Confirm and decline"}
          </button>
        </div>
      </form>
    {/if}
  {:else if holdLeft !== null}
    <div class="actions">
      <button type="button" class="btn btn-primary btn-sm" disabled={undoing} onclick={() => void undoSend()}>
        Undo
      </button>
    </div>
  {:else if !settled && !undone}
    {#if failure}<p class="note failure" role="alert">{failure}</p>{/if}
    {#if editing}
      <div class="memory-edit">
        <label class="note" for={`memory-edit-${approval.approval_id}`}>{isMemory ? "Edit what is saved" : "Edit the change, then apply your version"}</label>
        <textarea id={`memory-edit-${approval.approval_id}`} class:code={!isMemory} rows={isMemory ? 3 : 12} spellcheck={isMemory} bind:value={editText}></textarea>
        <div class="actions">
          <button type="button" class="btn btn-ghost btn-sm" onclick={() => (editing = false)}>Cancel</button>
          <button type="button" class="btn btn-primary btn-sm" disabled={busy || disabled || editText.trim() === ""}
            onclick={() => void (isMemory ? saveMemory(editText) : saveEditedFile())}>{isMemory ? "Save edited" : "Apply my version"}</button>
        </div>
      </div>
    {:else}
      <DecisionChoices
        approvalId={approval.approval_id}
        view={detail?.approval ?? null}
        yes={isMemory ? "Yes, save it" : undefined}
        recordOnly={detail?.executes_on_approval === false}
        canTell={approval.resumable !== false}
        {busy}
        {disabled}
        decide={(approve, options) => (approve && isMemory && !options ? saveMemory() : decide(approve, options))}
        onedit={editable ? startEditing : null}
        onnote={(note) => (ruleNote = note)}
      />
    {/if}
  {/if}
  {#if ruleNote}<p class="note rule-note" role="status">{ruleNote}</p>{/if}
</section>

<style>
  .mismatch { margin: 0; font-size: var(--text-sm); padding: var(--space-2); border: 1px solid var(--warn-border); border-radius: var(--r-sm); background: var(--warn-soft); }
  /* Not a message: no bubble, no avatar. Calm and minimal: a quiet card with
     one hairline edge; the attention colour is kept to the header, so the
     card says "needs you" without shouting it. */
  .safety-card {
    margin-top: var(--space-3);
    display: grid;
    gap: var(--approval-gap);
    border: 1px solid var(--approval-edge);
    border-radius: var(--approval-radius);
    background: var(--approval-bg);
    padding: var(--approval-pad);
    width: 680px;
    max-width: 100%;
    box-sizing: border-box;
    animation: card-in var(--motion-calm) var(--ease-calm);
  }
  .safety-card.expired {
    border-color: var(--neutral-border, var(--border));
  }
  header {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    font-size: var(--text-sm);
    color: var(--approval-attention);
  }
  .safety-card.expired header {
    color: var(--text-2);
  }
  .brand {
    font-weight: 600;
  }
  .batch {
    color: var(--text-3);
    font-size: var(--text-xs);
  }
  .status {
    margin-left: auto;
    font-size: var(--text-xs);
    font-weight: 500;
  }
  .ask { margin: 0; font-weight: 500; color: var(--text-1); overflow-wrap: anywhere; }
  .subject {
    margin: 0;
    padding: var(--space-2) var(--space-3);
    max-height: 12rem;
    overflow: auto;
    border-radius: var(--r-sm);
    background: var(--approval-quote-bg);
    color: var(--text-1);
    font-family: var(--font-mono);
    font-size: var(--text-sm);
    white-space: pre-wrap;
    overflow-wrap: anywhere;
  }
  .subject.prose { font-family: inherit; }
  .details summary { cursor: pointer; font-size: var(--text-xs); color: var(--text-2); }
  .details .rows { margin-top: var(--space-2); }
  .undo { margin-inline-start: var(--space-2); }
  .inline-diff { min-width: 0; }
  .rows {
    display: grid;
    gap: 0.3rem;
    margin: 0;
  }
  .rows div {
    display: grid;
    grid-template-columns: 9rem minmax(0, 1fr);
    gap: 0.6rem;
    font-size: var(--text-sm);
  }
  dt {
    color: var(--text-3);
  }
  dd {
    margin: 0;
    color: var(--text-1);
    overflow-wrap: anywhere;
  }
  .note {
    margin: 0;
    font-size: var(--text-xs);
    color: var(--text-2);
  }
  .note.failure {
    color: var(--danger);
  }
  @keyframes card-in {
    from { opacity: 0; }
  }
  @media (prefers-reduced-motion: reduce) {
    .safety-card { animation: none; }
  }
  .rule-link {
    margin-inline-start: var(--space-2);
    font-size: var(--text-xs);
  }
  .memory-edit {
    display: grid;
    gap: var(--space-2);
  }
  .memory-edit textarea {
    font: inherit;
    padding: var(--space-2) var(--space-3);
    border: 1px solid var(--border-strong);
    border-radius: var(--r-sm);
    background: var(--approval-quote-bg);
    color: var(--text-1);
    resize: vertical;
  }
  .memory-edit textarea.code {
    font-family: var(--font-mono);
    font-size: var(--text-xs);
    white-space: pre;
  }
  .critical-form {
    display: grid;
    gap: var(--space-2);
    max-width: 26rem;
  }
  .actions {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    flex-wrap: wrap;
  }
</style>
