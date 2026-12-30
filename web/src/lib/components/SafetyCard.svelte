<script lang="ts">
  import ApprovalDecisionButton from "./ApprovalDecisionButton.svelte";
  /**
   * QUI-P05 — the approval card ("Raiker Safety"), where the conversation parked.
   *
   * Drawn by the app from the approval record, never from a model's message,
   * and styled unlike any message: a model's text goes through the Markdown
   * renderer, which cannot produce this element or its `data-raiker-safety`
   * mark (see `Markdown.test.ts`). Answering here clears the same decision in
   * the top bar's count, the floating card and the Approvals queue, because
   * every one of them reads the same record and hears the same announcement.
   *
   * "Always allow" is offered only for one command's first words or one
   * website, read by the server from this approval, and kept until revoked
   * in Security. **Allow for this task** waits for limits the runtime can
   * enforce (QUI-P03). A
   * critical action keeps its password-or-code ceremony, here in the card.
   *
   * QUI-P06 — an approval nobody answered within the owner's time limit is
   * past deciding. The task did not proceed and does not proceed on its own;
   * the card says so and offers **Ask again**, which asks the same request
   * again as a new turn.
   *
   * QUI-F19 — allowing a connector write does not send it at once: the
   * server holds it for ten seconds, and the card says *Sending in 10 s* with
   * **Undo** while it waits. Undo (or Stop on the conversation) takes it back
   * and nothing is sent.
   */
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
  import LimitRuleForm from "./LimitRuleForm.svelte";
  import { alwaysAllowSubject, limitRuleReason } from "../limitRules";
  import { GRANT_TIMEOUT_SECONDS, GRANT_TTL_MINUTES, grantableCommand } from "../commandGrant";
  import { announcePermissionsChanged } from "../permissionSync";
  import { showToast } from "../toast.svelte";
  import type { AlwaysAllowOffer, LimitRuleLimits } from "../generated/apiContract";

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
  // QUI-F19 — seconds left in a held send's undo window, while it is held.
  let holdLeft = $state<number | null>(null);
  let undoing = $state(false);
  let undone = $state(false);
  // QUI-P05 — Allow for this task: the limits form, and what became of the rule.
  let limiting = $state(false);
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
  /**
   * A file change can be edited here before it is applied, as Claude Code
   * lets you adjust a proposed edit and then say Yes. The owner's version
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
        ? "That is the same as Raiker's version. Allow once instead."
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

  /**
   * Allow this once, then keep a rule with these limits for what follows.
   * The approval is decided first, so a rule the runtime refuses never leaves
   * the owner's decision unrecorded; the card then says the rule was not kept.
   */
  async function allowWithLimits(limits: LimitRuleLimits) {
    const allowed = await decide(true);
    if (!allowed) return;
    limiting = false;
    try {
      const made = await contract.createLimitRule(approval.approval_id, { limits });
      ruleNote = `Allowed. ${made.grant.limits_words.slice(0, 3).join(" · ")}.`;
      announcePermissionsChanged("rules");
    } catch (error) {
      ruleNote = `Allowed once. ${limitRuleReason(error instanceof ApiError ? error.reasonCode : null)}`;
    }
  }

  let offer = $state<AlwaysAllowOffer | null>(null);
  // Item 6 — "Always allow" is asked only once the owner has chosen Approve
  // once for the same command words or tool three times, counted in this
  // browser. The rule it makes is unchanged: listed and revoked in Security.
  const APPROVED_ONCE_KEY = "raiker.approvedOnce";
  const ASK_AFTER = 3;
  function approvedOnceCounts(): Record<string, number> {
    try {
      const parsed = JSON.parse(localStorage.getItem(APPROVED_ONCE_KEY) ?? "{}");
      return parsed && typeof parsed === "object" ? parsed : {};
    } catch {
      return {};
    }
  }
  function offerKey(item: AlwaysAllowOffer): string {
    return `${item.kind}:${item.subject}`;
  }
  function countApprovedOnce() {
    if (offer === null) return;
    const counts = approvedOnceCounts();
    counts[offerKey(offer)] = (counts[offerKey(offer)] ?? 0) + 1;
    try { localStorage.setItem(APPROVED_ONCE_KEY, JSON.stringify(counts)); } catch { /* private mode */ }
  }
  const askAlways = $derived(offer !== null && (approvedOnceCounts()[offerKey(offer)] ?? 0) >= ASK_AFTER);
  $effect(() => {
    if (detail === null || settled || critical) { offer = null; return; }
    let live = true;
    contract.alwaysAllowOffer(approval.approval_id).then(
      (answer) => { if (live) offer = answer.kind ? answer : null; },
      () => {},
    );
    return () => { live = false; };
  });

  /** Allow this one, then keep "always allow" for the same command words or site. */
  async function alwaysAllow() {
    const allowed = await decide(true);
    if (!allowed) return;
    try {
      await contract.createAlwaysAllow(approval.approval_id);
      ruleNote = offer
        ? `Allowed. “${alwaysAllowSubject(offer)}” now runs without asking, until you revoke it in Security.`
        : "Allowed.";
      announcePermissionsChanged("rules");
    } catch (error) {
      ruleNote = `Allowed once. ${limitRuleReason(error instanceof ApiError ? error.reasonCode : null)}`;
    }
  }

  /**
   * RU-07 — this exact command, in the sandbox, for this conversation for
   * eight hours. Moved here from the removed floating card, so the one place
   * a command is decided still offers it; nothing else is widened.
   */
  const grantWords = $derived(
    detail === null || settled || critical ? null : grantableCommand(detail.approval),
  );

  async function allowInConversation() {
    if (grantWords === null || busy || disabled || !detail?.approval.session_id) return;
    try {
      await api.putSessionCommandGrant(detail.approval.session_id, {
        commands: [grantWords],
        timeout_seconds: GRANT_TIMEOUT_SECONDS,
        ttl_minutes: GRANT_TTL_MINUTES,
      });
    } catch {
      ruleNote = "It was not allowed for this conversation. Nothing changed; choose again, or Allow once.";
      return;
    }
    if (await decide(true)) {
      ruleNote = `Allowed. “${grantWords.join(" ")}” runs without asking in this conversation for 8 hours.`;
    }
  }

  async function decide(approve: boolean): Promise<boolean> {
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
      });
      undone = result.status === "undone";
      const stored = (result.execution as { memory_id?: string } | undefined)?.memory_id;
      savedMemoryId = approve && typeof stored === "string" ? stored : null;
      publishApprovalResolved({
        approvalId: result.approval_id,
        sessionId: result.resume?.session_id ?? sessionId,
        turnId: result.resume?.turn_id ?? null,
        approved: approve,
      });
      if (approve) countApprovedOnce();
      onDecided?.(approve, result.resume?.resumable ?? false);
      return true;
    } catch (error) {
      if (error instanceof ApiError && error.reasonCode === "approval_expired") {
        expired = true;
        void readTimeLimit();
        onExpired?.(detail?.approval.action_id || approval.action_id);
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
  async function saveMemory(text: string | null = null): Promise<void> {
    const saved = await decide(true);
    if (!saved || savedMemoryId === null) return;
    const id = savedMemoryId;
    if (text !== null && text.trim() !== "" && text.trim() !== memoryText.trim()) {
      try {
        await api.editMemory(id, text.trim());
      } catch {
        showToast("Saved, but the edit was not applied. Edit it in Memory.", "error");
        return;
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
  }

  function startEditing() {
    editText = isMemory ? memoryText : (fileEdit?.value ?? "");
    editing = true;
  }

  /**
   * A for approve, D for don't, E for edit, while focus is inside this card
   * and not in a text field: a key never decides a card the owner is not on.
   */
  function onCardKey(event: KeyboardEvent) {
    if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
    const target = event.target as HTMLElement | null;
    if (target && (target.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName))) return;
    if (busy || disabled || settled || undone || expired || critical || limiting || editing) return;
    const key = event.key.toLowerCase();
    if (key === "a") {
      event.preventDefault();
      if (isMemory) void saveMemory();
      else void decide(true);
    } else if (key === "d") {
      event.preventDefault();
      void decide(false);
    } else if (key === "e") {
      event.preventDefault();
      if (editable) startEditing();
    }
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

<!-- The key handler hears only keys bubbling from this card's own buttons;
     the card itself takes no focus, so a key never decides a card the owner
     is not on. -->
<!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
<section
  class="safety-card"
  class:expired
  data-raiker-safety="approval"
  aria-label="Raiker Safety"
  onkeydown={onCardKey}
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

  <dl class="rows">
    {#each rows as row (row.key)}
      <div class:mismatch={row.key === "folder"} data-testid={`safety-${row.key}`}>
        <dt>{row.label}</dt>
        <dd>
          {row.value}
          {#if row.key === "why" && !settled && !expired}
            <a class="rule-link" href={ruleHref}>Change this rule</a>
          {/if}
        </dd>
      </div>
    {/each}
  </dl>

  {#if detail?.diff && (detail.preview_kind === "file_diff" || detail.preview_kind === "patch") && !expired}
    <!-- FIXED-1430 — RT-TOOL-04: the card said it writes "this exact change"
         while the change itself was a page away. It is shown here, collapsed
         and read-only; narrowing hunks still happens in Approvals. -->
    <div class="inline-diff" data-testid="safety-diff">
      <DiffView diff={detail.diff} path={detail.diff_path} open={detail.diff.split("\n").length <= 16} />
    </div>
  {/if}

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
  {:else if !settled && !undone && limiting}
    <LimitRuleForm
      approvalId={approval.approval_id}
      busy={busy || disabled}
      onallow={(limits) => void allowWithLimits(limits)}
      oncancel={() => (limiting = false)}
    />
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
    <div class="actions">
      <ApprovalDecisionButton decision="deny" shortcut="D" {busy} {disabled} onclick={() => void decide(false)} />
      {#if editable}
        <button type="button" class="btn btn-ghost btn-sm" aria-keyshortcuts="E" disabled={busy || disabled}
          onclick={startEditing}>Edit first<kbd aria-hidden="true">E</kbd></button>
      {/if}
      <!-- QUI-P05 — where policy allows: never on a critical action, which
           returns earlier with its own ceremony, nor on a question. -->
      <ApprovalDecisionButton decision="task" {busy} {disabled} onclick={() => (limiting = true)} />
      <ApprovalDecisionButton decision="approve" shortcut="A" {busy} {disabled}
        recordOnly={detail?.executes_on_approval === false}
        onclick={() => (isMemory ? void saveMemory() : void decide(true))} />
    </div>
    {/if}
    {#if offer !== null && askAlways}
      <div class="actions always-ask" role="group" aria-label="Always allow">
        <span class="note">You have approved <code>{alwaysAllowSubject(offer)}</code> {ASK_AFTER} times. Always allow it?</span>
        <button type="button" class="btn btn-ghost btn-sm" disabled={busy || disabled}
          title="Until you revoke it in Settings → Security" onclick={() => void alwaysAllow()}>
          Always allow
        </button>
      </div>
    {/if}
    {#if grantWords !== null}
      <div class="actions">
        <button type="button" class="btn btn-ghost btn-sm" disabled={busy || disabled}
          onclick={() => void allowInConversation()}>
          Allow <code>{grantWords.join(" ")}</code> in this conversation
        </button>
      </div>
    {/if}
  {/if}
  {#if ruleNote}<p class="note rule-note" role="status">{ruleNote}</p>{/if}
</section>

<style>
  .mismatch { padding: var(--space-2); border: 1px solid var(--warn-border); border-radius: var(--r-sm); background: var(--warn-soft); }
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
    max-width: 680px;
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
    font-weight: 650;
  }
  .inline-diff { margin: 0 0 var(--space-3); min-width: 0; }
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
  kbd {
    margin-inline-start: var(--space-2);
    font: inherit;
    font-size: var(--text-xs);
    opacity: 0.65;
  }
  .actions {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    flex-wrap: wrap;
  }
</style>
