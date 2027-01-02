<script lang="ts">
  /**
   * A mid-task question, as a card where the conversation parked.
   *
   * The turn asked with `ask_owner_question`, which parks it through the
   * approval transport without being an approval. The options are a numbered
   * list and the last line is always the owner's own words. A lone question
   * with one answer is sent by picking it. Several questions have a tab each,
   * can be gone back to, and end on a review before anything is sent. The
   * answer goes through the question's own route, which refuses any label it
   * did not offer, and the turn continues with exactly what was chosen.
   * Nothing is granted.
   *
   * The model wrote the questions and options, so they are rendered as data
   * (Svelte escapes them); the card itself is drawn by the app.
   */
  import { api, ApiError } from "../api";
  import type { OwnerQuestion, OwnerQuestionAnswered } from "../apiTypes";
  import { publishApprovalResolved } from "../approvalResume";
  import { clarifyBody, clarifyText, ownerQuestions, previewFor, type ClarifyReply } from "../clarify";
  import { failure } from "../errorCopy";
  import { explainReasonCode } from "../reasonCodes";
  import { shownInline } from "../inlineDecisions.svelte";
  import ChoiceList from "./ChoiceList.svelte";

  let {
    approvalId,
    questions: given = null,
    sessionId = null,
    disabled = false,
    onAnswered,
  }: {
    approvalId: string;
    /** The questions, when the surface already holds them; otherwise read from the approval. */
    questions?: OwnerQuestion[] | null;
    sessionId?: string | null;
    /** A turn is streaming, so nothing here may start another. */
    disabled?: boolean;
    /** The answer was recorded; `resumable` says whether the parked turn can continue. */
    onAnswered?: (resumable: boolean, result: OwnerQuestionAnswered) => void;
  } = $props();

  let loaded = $state<OwnerQuestion[] | null>(null);
  let unreadable = $state(false);
  const questions = $derived(given ?? loaded ?? []);
  $effect(() => {
    if (given !== null || loaded !== null) return;
    void api
      .approval(approvalId)
      .then((detail) => {
        loaded = ownerQuestions({ tool_name: detail.approval.tool_name, arguments: detail.arguments }) ?? [];
        unreadable = loaded.length === 0;
      })
      .catch(() => (unreadable = true));
  });

  /** The question on show; one past the last is the review. */
  let index = $state(0);
  let replies = $state<(ClarifyReply | undefined)[]>([]);
  let picked = $state<string[]>([]);
  let typed = $state("");
  let own = $state<HTMLInputElement | null>(null);
  let sent = $state<string | null>(null);
  let busy = $state(false);
  let problem = $state<string | null>(null);
  const uid = $derived(`clarify-${approvalId}`);

  const several = $derived(questions.length > 1);
  const reviewing = $derived(several && index >= questions.length);
  const current = $derived(questions[Math.min(index, questions.length - 1)]);
  const ready = $derived(picked.length > 0 || typed.trim() !== "");
  const open = $derived(!disabled && !busy && sent === null);
  // The preview of what was picked; looking is not choosing, so the
  // recommended option is tagged but never pre-selected, and a question whose
  // options have previews waits for Continue instead of sending on a pick.
  const preview = $derived(current ? previewFor(current, picked) : null);
  const picksDecide = $derived(
    current !== undefined && !current.multiSelect && !current.options.some((option) => option.preview),
  );

  function show(next: number): void {
    const kept = replies[next];
    index = next;
    picked = kept ? [...kept.picked] : [];
    typed = kept?.typed ?? "";
    problem = null;
  }

  function pick(label: string): void {
    if (!open) return;
    if (current.multiSelect) {
      picked = picked.includes(label) ? picked.filter((item) => item !== label) : [...picked, label];
      return;
    }
    picked = [label];
    // One answer only: picking an option replaces words typed before it.
    typed = "";
    if (picksDecide) void keep({ picked: [label], typed: "", skipped: false });
  }

  async function keep(reply: ClarifyReply): Promise<void> {
    const next = [...replies];
    next[index] = reply;
    replies = next;
    if (!several) return send();
    // On to the next question still without an answer, else the review.
    const later = questions.findIndex((_, at) => next[at] === undefined && at > index);
    const earlier = questions.findIndex((_, at) => next[at] === undefined);
    show(later >= 0 ? later : earlier >= 0 ? earlier : questions.length);
  }

  async function send(): Promise<void> {
    const all = questions.map((_, at) => replies[at] ?? { picked: [], typed: "", skipped: true });
    busy = true;
    problem = null;
    try {
      const result: OwnerQuestionAnswered = await api.answerOwnerQuestion(approvalId, clarifyBody(questions, all));
      sent = clarifyText(questions, all);
      publishApprovalResolved({
        approvalId,
        sessionId: result.resume?.session_id ?? sessionId,
        turnId: result.resume?.turn_id ?? null,
        approved: true,
      });
      onAnswered?.(Boolean(result.resume?.resumable), result);
    } catch (error) {
      // The answers stay as chosen, so trying again is one press. A lost
      // reply is not a refusal: the host may have taken the answer.
      const explained = error instanceof ApiError && error.status < 500 ? explainReasonCode(error.reasonCode) : null;
      problem =
        error instanceof ApiError && error.reasonCode === "question_already_answered"
          ? "This question was already answered, in another tab or on Approvals."
          : explained
            ? `${explained.plain} ${explained.remediation ?? ""}`.trim()
            : failure(
                "The answer was not confirmed",
                "It may have reached the turn; your choices are still here.",
                "Check whether the question is still waiting before answering again.",
                error,
              );
    } finally {
      busy = false;
    }
  }

  function confirm(): void {
    if (!ready || !open) return;
    const words = typed.trim();
    void keep({ picked: current.multiSelect || words === "" ? [...picked] : [], typed: words, skipped: false });
  }

  function skip(): void {
    if (!open) return;
    void keep({ picked: [], typed: "", skipped: true });
  }

  /**
   * The number after the last option opens the owner's own words, and Left and
   * Right move between questions, but not while words are being typed.
   */
  function onkeydown(event: KeyboardEvent): void {
    if (!open || event.altKey || event.ctrlKey || event.metaKey) return;
    if (/^(INPUT|TEXTAREA)$/.test((event.target as HTMLElement).tagName)) return;
    if (!reviewing && current?.options.length && event.key === String(current.options.length + 1)) {
      event.preventDefault();
      own?.focus();
      return;
    }
    if (!several) return;
    if (event.key === "ArrowLeft" && index > 0) show(index - 1);
    else if (event.key === "ArrowRight" && index < questions.length) show(index + 1);
    else return;
    event.preventDefault();
  }

  function replyWords(reply: ClarifyReply | undefined): string {
    if (reply === undefined || reply.skipped) return "Skipped";
    return [...reply.picked, ...(reply.typed ? [reply.typed] : [])].join(", ");
  }
</script>

<!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
<section class="clarify" aria-labelledby={`${uid}-q`} data-testid="clarify-card" data-decision-waiting use:shownInline={approvalId} {onkeydown}>
  <header>
    <span class="status" class:waiting={sent === null} role="status">{sent === null ? "Waiting for your answer" : "Answered"}</span>
    {#if several && sent === null && !reviewing}<span class="count">{index + 1} of {questions.length}</span>{/if}
  </header>
  {#if sent !== null}
    <p class="sent" id={`${uid}-q`}>{sent}</p>
  {:else if questions.length === 0}
    <p class="sent" id={`${uid}-q`}>
      {unreadable ? "Raiker could not read this question here. Answer it on Approvals." : "Reading the question…"}
    </p>
    {#if unreadable}<a class="btn btn-ghost btn-sm" href="#/approvals">Open Approvals</a>{/if}
  {:else}
    {#if several}
      <nav class="steps" aria-label="Questions">
        {#each questions as question, at (question.question)}
          <button type="button" class="step" aria-current={at === index ? "step" : undefined} disabled={!open} onclick={() => show(at)}
            >{question.header || `Question ${at + 1}`}{#if replies[at]}<span aria-hidden="true">✓</span><span class="sr-only">, answered</span>{/if}</button>
        {/each}
        <button type="button" class="step" aria-current={reviewing ? "step" : undefined} disabled={!open} onclick={() => show(questions.length)}>Review</button>
      </nav>
    {:else if current.header}<p class="header">{current.header}</p>{/if}
    {#if reviewing}
      <p class="question" id={`${uid}-q`}>Send these answers?</p>
      <dl class="review">
        {#each questions as question, at (question.question)}
          <div><dt>{question.question}</dt><dd class:skipped={!replies[at] || replies[at]?.skipped}>{replyWords(replies[at])}</dd></div>
        {/each}
      </dl>
      {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
      <div class="actions">
        <button type="button" class="btn btn-ghost btn-sm" disabled={!open} onclick={() => show(questions.length - 1)}>Back</button>
        <button type="button" class="btn btn-primary btn-sm" disabled={!open} onclick={() => void send()}>{busy ? "Sending…" : "Send answers"}</button>
      </div>
    {:else}
      <p class="question" id={`${uid}-q`}>{current.question}</p>
      {#if current.multiSelect}<p class="header">Pick any that apply.</p>{/if}
      {#key index}
        {#if current.options.length > 0}
          <ChoiceList
            label={current.question}
            multiple={current.multiSelect}
            {picked}
            disabled={!open}
            choices={current.options.map((option) => ({
              id: option.label,
              label: option.label,
              detail: option.description || undefined,
              tag: option.recommended ? "Recommended" : undefined,
            }))}
            onpick={pick}
          />
          {#if preview}<pre class="preview" aria-label="Preview of your choice" data-testid="clarify-preview">{preview}</pre>{/if}
        {/if}
      {/key}
      <div class="own">
        {#if current.options.length > 0 && current.options.length < 9}<span class="number" aria-hidden="true">{current.options.length + 1}</span>{/if}
        <input
          bind:this={own}
          class="typed"
          type="text"
          maxlength="1500"
          aria-label={current.options.length > 0 ? "Something else, in your own words" : "Your answer"}
          placeholder={current.options.length > 0 ? "Something else…" : "Type your answer"}
          bind:value={typed}
          disabled={!open}
          onkeydown={(event) => {
            if (event.key === "Enter" && !event.isComposing) {
              event.preventDefault();
              confirm();
            }
          }}
        />
      </div>
      {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
      <div class="actions">
        <button type="button" class="btn btn-ghost btn-sm" disabled={!open} onclick={skip}>Skip</button>
        {#if ready || !picksDecide || current.options.length === 0}
          <button type="button" class="btn btn-primary btn-sm" disabled={!open || !ready} onclick={confirm}
            >{busy ? "Sending…" : several ? "Next" : "Send answer"}</button>
        {/if}
      </div>
    {/if}
  {/if}
</section>

<style>
  .clarify{margin-top:var(--space-3);padding:var(--approval-pad);border:1px solid var(--approval-edge);border-radius:var(--approval-radius);background:var(--approval-bg);display:grid;gap:var(--space-3);width:680px;max-width:100%;box-sizing:border-box}
  header{display:flex;align-items:center;justify-content:space-between;gap:var(--space-2);font-size:var(--text-xs)}
  .status{font-weight:500;color:var(--text-3)}
  .status.waiting{color:var(--approval-attention)}
  .count,.header{font-size:var(--text-xs);color:var(--text-3);margin:0}
  .steps{display:flex;gap:var(--space-1);overflow-x:auto;scrollbar-width:none}
  .step{display:inline-flex;gap:.3rem;align-items:center;padding:.3rem .65rem;min-height:2rem;border:1px solid transparent;border-radius:var(--r-sm);background:none;color:var(--text-2);font:inherit;font-size:var(--text-xs);white-space:nowrap;cursor:pointer}
  .step[aria-current]{border-color:var(--border);background:var(--sunken);color:var(--text-1);font-weight:500}
  .question{margin:0;font-weight:600;color:var(--text-1);overflow-wrap:anywhere}
  .preview{margin:var(--space-2) 0 0;padding:var(--space-2);max-height:14rem;overflow:auto;border:1px solid var(--border);border-radius:var(--r-sm);background:var(--sunken);font-family:var(--font-mono);font-size:var(--text-xs);white-space:pre-wrap;color:var(--text-1)}
  .own{display:flex;align-items:center;gap:var(--space-3);margin-top:calc(var(--space-1) - var(--space-3));padding:0 .65rem;min-height:2.5rem;border:1px solid var(--border);border-radius:var(--r-sm);background:var(--surface)}
  .own:focus-within{border-color:var(--accent)}
  .number{min-width:1.35rem;padding:.05rem .25rem;border-radius:var(--r-sm);background:var(--sunken);color:var(--text-2);font-size:var(--text-xs);font-variant-numeric:tabular-nums;text-align:center}
  .typed{flex:1;min-width:0;min-height:2.4rem;padding:0;border:0;outline:0;background:none;color:var(--text-1);font:inherit;font-size:var(--text-sm)}
  .review{display:grid;gap:var(--space-2);margin:0;font-size:var(--text-sm)}
  .review dt{color:var(--text-3)}
  .review dd{margin:0;color:var(--text-1);overflow-wrap:anywhere}
  .review dd.skipped{color:var(--text-3)}
  .actions{display:flex;justify-content:flex-end;gap:var(--space-2)}
  .sent{margin:0;font-size:var(--text-sm);color:var(--text-1);white-space:pre-line;overflow-wrap:anywhere}
  .problem{margin:0;font-size:var(--text-sm);color:var(--danger)}
  @media (max-width: 40rem){.step{min-height:2.75rem}}
</style>
