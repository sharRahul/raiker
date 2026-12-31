<script lang="ts">
  /**
   * Memory › Suggestions — one suggestion in focus at a time.
   *
   * A decision moves on to the next, so a list is read once from top to
   * bottom. Nothing is kept that was not on screen: only the suggestion in
   * focus can be ticked, there is no way to keep the rest unseen, and one that
   * is personal, repeats a memory or changes a project is left out of keeping
   * several at once. The server holds that last rule as well.
   *
   * The keys belong to this review: they act only while focus is inside it and
   * never while the owner is typing.
   */
  import { tick } from "svelte";
  import Icon from "./Icon.svelte";
  import { api, ApiError } from "../api";
  import type { MemoryProposal } from "../apiTypes";
  import { failure } from "../errorCopy";
  import { proposalEvidence } from "../memoryEvidence";
  import { explainReasonCode } from "../reasonCodes";
  import { reviewKeys } from "../reviewKeys";

  let { proposals, onchanged }: {
    proposals: MemoryProposal[];
    /** Something was decided or undone here; the page's other counts are old. */
    onchanged: () => void | Promise<void>;
  } = $props();

  /** The most the server decides in one request. */
  const TOGETHER = 50;
  type Decision = "approved" | "rejected";
  interface Decided { proposal: MemoryProposal; decision: Decision; memoryId: string | null }

  const OWN_DECISION: Record<string, string> = {
    secret: "It looks like a password or key.",
    personal: "It holds personal details.",
    reads_like_instruction: "It reads like an instruction to the assistant.",
    changes_check: "Keeping it also changes this project's check, which cannot be undone here.",
    repeats_memory: "It repeats a memory you already have.",
  };
  /** A reason this page has no words for still needs its own decision. */
  const ownDecision = (item: MemoryProposal) =>
    item.own_decision === null ? null : (OWN_DECISION[item.own_decision ?? ""] ?? "Read this one by itself.");

  // Decided here but perhaps still in the page's last read, so a slow read
  // never brings one back under the owner's hands.
  let gone = $state<Record<string, boolean>>({});
  let reopened = $state<MemoryProposal[]>([]);
  let focusId = $state<string | null>(null);
  let lastIndex = $state(0);
  let ticked = $state<string[]>([]);
  let draft = $state<string | null>(null);
  let history = $state<Decided[][]>([]);
  let kept = $state(0);
  let dismissed = $state(0);
  let busy = $state(false);
  let notice = $state<string | null>(null);
  let problem = $state<string | null>(null);
  let card = $state<HTMLElement>();
  let field = $state<HTMLTextAreaElement>();

  const items = $derived([
    ...proposals,
    ...reopened.filter((item) => !proposals.some((other) => other.candidate_id === item.candidate_id)),
  ].filter((item) => !gone[item.candidate_id]));
  const index = $derived.by(() => {
    const at = items.findIndex((item) => item.candidate_id === focusId);
    return at >= 0 ? at : Math.min(lastIndex, Math.max(items.length - 1, 0));
  });
  const current = $derived(items[index] as MemoryProposal | undefined);
  const selected = $derived(items.filter((item) => ticked.includes(item.candidate_id)));
  const keepable = $derived(selected.filter((item) => ownDecision(item) === null));
  const own = $derived(current ? ownDecision(current) : null);

  function show(at: number) {
    lastIndex = Math.max(0, Math.min(at, items.length - 1));
    focusId = items[lastIndex]?.candidate_id ?? null;
  }

  function move(step: number) {
    if (busy || draft !== null || items.length === 0) return;
    show(index + step);
    void refocus();
  }

  /** Keep focus in the review, so the next key acts on what is now shown. */
  async function refocus() {
    await tick();
    card?.focus();
  }

  async function send(item: MemoryProposal, decision: Decision, text?: string): Promise<Decided> {
    const result = await api.decideMemoryProposal(item.candidate_id, {
      decision,
      edited_text: text,
      reason: decision === "rejected" ? "Dismissed in review" : "",
      expected_decision: item.decision,
    });
    return settled(item, decision, result?.memory_id ?? null);
  }

  function settled(item: MemoryProposal, decision: Decision, memoryId: string | null): Decided {
    gone = { ...gone, [item.candidate_id]: true };
    ticked = ticked.filter((id) => id !== item.candidate_id);
    if (decision === "approved") kept += 1; else dismissed += 1;
    return { proposal: item, decision, memoryId };
  }

  function refusal(reason: string | null | undefined): string | null {
    if (reason === "stale_memory_proposal")
      return "This suggestion was decided somewhere else, so nothing was changed here.";
    if (reason === "memory_proposal_needs_own_decision") return explainReasonCode(reason)?.plain ?? reason;
    return null;
  }

  function explain(error: unknown): string {
    return (error instanceof ApiError && refusal(error.reasonCode)) || failure("The decision was not saved", "The suggestion is still waiting.", "Try again.", error);
  }

  async function decide(decision: Decision, text?: string) {
    const item = current;
    if (!item || busy) return;
    busy = true;
    problem = notice = null;
    const at = index;
    try {
      history = [...history, [await send(item, decision, text)]];
      draft = null;
      show(at);
      notice = decision === "approved" ? "Kept." : "Dismissed.";
    } catch (error) {
      problem = explain(error);
    } finally {
      busy = false;
    }
    await refocus();
    await onchanged();
  }

  async function decideSelected(decision: Decision) {
    const chosen = decision === "approved" ? keepable : selected;
    if (busy || chosen.length === 0) return;
    busy = true;
    problem = notice = null;
    const done: Decided[] = [];
    let failed = 0;
    for (let at = 0; at < chosen.length; at += TOGETHER) {
      const part = chosen.slice(at, at + TOGETHER);
      try {
        const answer = await api.decideMemoryProposals(decision, part);
        for (const item of part) {
          const result = answer.results.find((other) => other.candidate_id === item.candidate_id);
          if (result?.ok) {
            done.push(settled(item, decision, result.memory_id));
          } else {
            failed += 1;
            problem = refusal(result?.reason_code) ?? explain(null);
          }
        }
      } catch (error) {
        failed += part.length;
        problem = explain(error);
      }
    }
    if (done.length > 0) history = [...history, done];
    notice = `${decision === "approved" ? "Kept" : "Dismissed"} ${done.length}.${failed > 0 ? ` ${failed} still waiting.` : ""}`;
    show(index);
    busy = false;
    await refocus();
    await onchanged();
  }

  async function undo() {
    const last = history.at(-1);
    if (busy || !last) return;
    busy = true;
    problem = notice = null;
    const left: Decided[] = [];
    let back: string | null = null;
    for (const entry of last) {
      const id = entry.proposal.candidate_id;
      try {
        await api.reopenMemoryProposal(id, { expected_decision: entry.decision, memory_id: entry.memoryId });
        if (entry.decision === "approved") kept -= 1; else dismissed -= 1;
        gone = Object.fromEntries(Object.entries(gone).filter(([key]) => key !== id));
        reopened = [...reopened.filter((item) => item.candidate_id !== id), entry.proposal];
        back ??= id;
      } catch (error) {
        // A refusal is final and would block every earlier undo; anything else may be tried again.
        if (!(error instanceof ApiError && error.reasonCode)) left.push(entry);
        problem = error instanceof ApiError && error.reasonCode
          ? `Not undone. ${explainReasonCode(error.reasonCode)?.plain ?? error.reasonCode}`
          : failure("It was not undone", "The decision stands.", "Choose Undo to try again.", error);
      }
    }
    history = left.length > 0 ? [...history.slice(0, -1), left] : history.slice(0, -1);
    if (back !== null) {
      show(items.findIndex((item) => item.candidate_id === back));
      notice = last.length === 1 ? "Undone. It is waiting again." : `Undone. ${last.length - left.length} waiting again.`;
    }
    busy = false;
    await refocus();
    await onchanged();
    // The page has read the list again, so it is the one to believe.
    reopened = [];
  }

  async function edit() {
    if (!current || busy) return;
    draft = current.text;
    await tick();
    field?.focus();
  }

  function cancelEdit() {
    draft = null;
    void refocus();
  }

  function toggle(id: string) {
    ticked = ticked.includes(id) ? ticked.filter((other) => other !== id) : [...ticked, id];
  }

  function onkey(key: string): boolean {
    if (draft !== null) {
      if (key !== "Escape") return false;
      cancelEdit();
      return true;
    }
    if (key === "u" && history.length > 0) void undo();
    else if (current === undefined) return false;
    else if (key === "k") void decide("approved");
    else if (key === "x") void decide("rejected");
    else if (key === "e") void edit();
    else if (key === "s") toggle(current.candidate_id);
    else if (key === "ArrowDown" || key === "ArrowRight") move(1);
    else if (key === "ArrowUp" || key === "ArrowLeft") move(-1);
    else return false;
    return true;
  }
</script>

{#if items.length > 0 || history.length > 0 || problem !== null}
  <section class="review" aria-labelledby="memory-review-h" data-testid="memory-review" use:reviewKeys={{ onkey, typing: draft !== null }}>
    <div class="head">
      <h3 id="memory-review-h">Suggestions to review</h3>
      <span class="count">{items.length === 0 ? "None left" : `${index + 1} of ${items.length}`}{kept + dismissed > 0 ? ` · ${kept} kept, ${dismissed} dismissed` : ""}</span>
    </div>

    {#if current}
      <div class="suggestion" role="group" tabindex="-1" bind:this={card} aria-label={`Suggestion ${index + 1} of ${items.length}`}>
        {#if draft !== null}
          <textarea class="input" rows="4" bind:value={draft} bind:this={field} disabled={busy} aria-label="Edit suggested memory"></textarea>
        {:else}
          <p class="text">{current.text}</p>
        {/if}
        <p class="facts">
          {current.source_role === "assistant" ? "Raiker wrote this" : current.source_role === "user" ? "From your own words" : "Suggested by Raiker"}
          · Applies to {current.scope} · <span title={proposalEvidence(current.confidence).why}>{proposalEvidence(current.confidence).label}</span>
        </p>
        {#if current.similar_memory}
          <p class="caution" role="note" data-testid="near-duplicate">
            <Icon name="copy" size="sm" />
            <span>{current.similar_memory.basis === "meaning" ? "Says the same as" : "Nearly the same as"} a memory you have: “{current.similar_memory.text}”. Keeping this keeps both.</span>
          </p>
        {/if}
        {#if own !== null}
          <p class="own" data-testid="own-decision">{own} Keep it by itself, not with others.</p>
        {/if}
        <details><summary>View source details</summary><p>Source event: {current.source_event_id}. The original event remains governed by its session access.</p></details>

        <div class="actions">
          {#if draft !== null}
            <button type="button" class="btn btn-primary btn-sm" disabled={busy || !draft.trim()} onclick={() => void decide("approved", draft ?? "")}>Keep this version</button>
            <button type="button" class="btn btn-ghost btn-sm" disabled={busy} onclick={cancelEdit}>Cancel</button>
          {:else}
            <button type="button" class="btn btn-primary btn-sm" disabled={busy} aria-keyshortcuts="K" onclick={() => void decide("approved")}>Keep<kbd aria-hidden="true">K</kbd></button>
            <button type="button" class="btn btn-sm" disabled={busy} aria-keyshortcuts="E" onclick={() => void edit()}>Edit<kbd aria-hidden="true">E</kbd></button>
            <button type="button" class="btn btn-sm" disabled={busy} aria-keyshortcuts="X" onclick={() => void decide("rejected")}>Dismiss<kbd aria-hidden="true">X</kbd></button>
            <label class="select-one">
              <input type="checkbox" checked={ticked.includes(current.candidate_id)} disabled={busy} aria-keyshortcuts="S" onchange={() => current && toggle(current.candidate_id)} />
              Select<kbd aria-hidden="true">S</kbd>
            </label>
            <span class="spacer"></span>
            <button type="button" class="btn btn-ghost btn-sm" disabled={busy || index === 0} aria-label="Previous suggestion" aria-keyshortcuts="ArrowUp" onclick={() => move(-1)}>Previous<kbd aria-hidden="true">↑</kbd></button>
            <button type="button" class="btn btn-ghost btn-sm" disabled={busy || index >= items.length - 1} aria-label="Next suggestion" aria-keyshortcuts="ArrowDown" onclick={() => move(1)}>Next<kbd aria-hidden="true">↓</kbd></button>
          {/if}
        </div>
      </div>
    {:else}
      <p class="text" tabindex="-1" bind:this={card}>Every suggestion here has a decision.</p>
    {/if}

    {#if selected.length > 0 && draft === null}
      <div class="bulk" role="group" aria-label="Selected suggestions">
        <span>{selected.length} selected{#if keepable.length < selected.length}. {selected.length - keepable.length} can only be kept one at a time{/if}</span>
        <button type="button" class="btn btn-sm" disabled={busy || keepable.length === 0} onclick={() => void decideSelected("approved")}>Keep selected ({keepable.length})</button>
        <button type="button" class="btn btn-sm" disabled={busy} onclick={() => void decideSelected("rejected")}>Dismiss selected ({selected.length})</button>
      </div>
    {/if}

    <div class="after">
      <span role="status">{notice ?? ""}</span>
      {#if history.length > 0 && draft === null}
        <button type="button" class="btn btn-ghost btn-sm" disabled={busy} aria-keyshortcuts="U" onclick={() => void undo()}>Undo<kbd aria-hidden="true">U</kbd></button>
      {/if}
    </div>
    {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
  </section>
{/if}

<style>
  .review { margin-bottom: var(--space-5); }
  .head { display: flex; flex-wrap: wrap; align-items: baseline; justify-content: space-between; gap: var(--space-2); margin-bottom: var(--space-3); }
  h3 { margin: 0; }
  .count { color: var(--text-2); font-size: var(--text-sm); font-variant-numeric: tabular-nums; }
  .suggestion { padding: var(--space-4); border: 1px solid var(--border-strong); border-radius: var(--r-lg); background: var(--surface); }
  .suggestion:focus, .text:focus { outline: none; }
  .review:focus-within .suggestion { border-color: var(--accent-border); }
  .suggestion:focus-visible, .text:focus-visible { outline: 2px solid var(--focus-ring); outline-offset: 2px; }
  .text { margin: 0; color: var(--text-1); font-size: var(--text-lg); line-height: 1.45; white-space: pre-wrap; overflow-wrap: anywhere; }
  textarea { width: 100%; box-sizing: border-box; resize: vertical; }
  .facts, .own, details { margin: var(--space-2) 0 0; color: var(--text-2); font-size: var(--text-sm); }
  .own { color: var(--text-1); }
  summary { cursor: pointer; }
  .caution {
    display: flex; align-items: baseline; gap: 0.4rem; margin: var(--space-2) 0 0; padding: 0.4rem 0.6rem;
    border-radius: var(--r-md); background: var(--warn-soft); color: var(--text-1); font-size: var(--text-sm);
  }
  .caution :global(svg) { flex: none; align-self: center; color: var(--warn); }
  .actions, .bulk, .after { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-2); margin-top: var(--space-3); }
  .bulk { padding: var(--space-3); border: 1px solid var(--border); border-radius: var(--r-md); background: var(--sunken); font-size: var(--text-sm); }
  .after { min-height: 32px; margin-top: var(--space-2); color: var(--text-2); font-size: var(--text-sm); }
  .select-one { display: inline-flex; align-items: center; gap: 0.35rem; font-size: var(--text-sm); }
  .spacer { flex: 1; }
  kbd { margin-inline-start: var(--space-2); font: inherit; font-size: var(--text-xs); opacity: 0.65; }
  .problem { margin: var(--space-2) 0 0; color: var(--danger); font-size: var(--text-sm); }
</style>
