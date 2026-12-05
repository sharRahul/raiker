<script lang="ts">
  /**
   * Review 07 §2 — "Remember this", taught on purpose from one exchange.
   *
   * The owner edits the fact, chooses who it is about (them, every project; or
   * this project only) and how long it lasts, and only then saves. Saving goes
   * through the same governed proposal → human decision path Suggestions uses,
   * so the same rules apply (secret-like text is refused). It says
   * "Remembered" only once the decision's receipt names the saved memory.
   *
   * A fact that repeats or may contradict an approved one stops before saving
   * and asks: replace the old one, or keep both.
   */
  import { api } from "../api";
  import type { CorrectionProposed } from "../generated/apiContract";
  import { failure } from "../errorCopy";

  let {
    sessionId,
    turnId,
    text,
    onclose,
  }: { sessionId: string; turnId: string; text: string; onclose: () => void } = $props();

  const EXPIRIES = [
    { id: "never", label: "Until I forget it", days: null },
    { id: "week", label: "One week", days: 7 },
    { id: "month", label: "30 days", days: 30 },
  ] as const;

  // Seeded once from the exchange; the owner's edits are the draft from then on.
  // svelte-ignore state_referenced_locally
  let fact = $state(text.trim().slice(0, 500));
  let scope = $state<"user" | "project">("user");
  let expiry = $state<(typeof EXPIRIES)[number]["id"]>("never");
  let phase = $state<"edit" | "saving" | "conflict" | "saved">("edit");
  let proposal = $state<CorrectionProposed | null>(null);
  let problem = $state<string | null>(null);

  function expiresAt(): string | null {
    const days = EXPIRIES.find((option) => option.id === expiry)?.days ?? null;
    return days === null ? null : new Date(Date.now() + days * 86_400_000).toISOString();
  }

  async function approve(candidate: CorrectionProposed): Promise<void> {
    const decided = await api.decideMemoryProposal(candidate.candidate_id, {
      decision: "approved",
      expected_decision: "deferred",
    });
    if (!decided.memory_id) throw new Error("memory_not_saved");
    const until = expiresAt();
    if (until !== null) await api.setMemoryExpiry(decided.memory_id, until);
    phase = "saved";
  }

  async function save(): Promise<void> {
    const clean = fact.trim();
    if (clean === "") return;
    phase = "saving";
    problem = null;
    try {
      const proposed = await api.proposeCorrectionMemory({ text: clean, session_id: sessionId, turn_id: turnId, scope });
      proposal = proposed;
      if (proposed.similar_memory) {
        phase = "conflict";
        return;
      }
      await approve(proposed);
    } catch (error) {
      phase = "edit";
      problem = failure("It was not remembered", "Nothing was saved.", "Try again, or add it in Memory.", error);
    }
  }

  /** Keep both: the new fact is saved beside the old one. */
  async function keepBoth(): Promise<void> {
    if (proposal === null) return;
    phase = "saving";
    try {
      await approve(proposal);
    } catch (error) {
      phase = "conflict";
      problem = failure("It was not remembered", "Nothing was saved.", "Try again, or add it in Memory.", error);
    }
  }

  /** Replace: the old fact is corrected to the new wording; the proposal is declined. */
  async function replace(): Promise<void> {
    if (proposal === null || !proposal.similar_memory) return;
    phase = "saving";
    try {
      await api.correctMemory(proposal.similar_memory.memory_id, proposal.text, "Replaced from a conversation");
      await api.decideMemoryProposal(proposal.candidate_id, {
        decision: "rejected",
        reason: "Replaced the existing memory instead",
        expected_decision: "deferred",
      });
      phase = "saved";
    } catch (error) {
      phase = "conflict";
      problem = failure("It was not replaced", "The old memory is unchanged.", "Try again, or edit it in Memory.", error);
    }
  }
</script>

{#if phase === "saved"}
  <p class="remember" role="status">
    Remembered. The next answer uses it. <a href="#/memory?tab=memories">Open Memory</a>
    <button type="button" class="btn btn-ghost btn-sm" onclick={onclose}>Close</button>
  </p>
{:else}
  <section class="remember" aria-label="Remember this">
    {#if phase === "conflict" && proposal?.similar_memory}
      <p>This is close to something Raiker already remembers:</p>
      <blockquote>{proposal.similar_memory.text}</blockquote>
      <div class="row">
        <button type="button" class="btn btn-soft btn-sm" onclick={() => void replace()}>Replace it</button>
        <button type="button" class="btn btn-ghost btn-sm" onclick={() => void keepBoth()}>Keep both</button>
        <button type="button" class="btn btn-ghost btn-sm" onclick={onclose}>Cancel</button>
      </div>
    {:else}
      <label class="field">
        <span>What should Raiker remember?</span>
        <textarea bind:value={fact} rows="2" maxlength="500"></textarea>
      </label>
      <fieldset class="row">
        <legend>About</legend>
        <label><input type="radio" bind:group={scope} value="user" /> Me, in every project</label>
        <label><input type="radio" bind:group={scope} value="project" /> This project only</label>
      </fieldset>
      <label class="field inline">
        <span>Keep it</span>
        <select bind:value={expiry}>
          {#each EXPIRIES as option (option.id)}<option value={option.id}>{option.label}</option>{/each}
        </select>
      </label>
      <div class="row">
        <button type="button" class="btn btn-soft btn-sm" disabled={phase === "saving" || fact.trim() === ""} onclick={() => void save()}
          >{phase === "saving" ? "Saving…" : "Remember"}</button
        >
        <button type="button" class="btn btn-ghost btn-sm" disabled={phase === "saving"} onclick={onclose}>Cancel</button>
      </div>
    {/if}
    {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
  </section>
{/if}

<style>
  .remember{display:grid;gap:var(--space-2);margin:var(--space-2) 0 0;padding:var(--space-3);border:1px solid var(--border);border-radius:var(--r-md);background:var(--surface);font-size:var(--text-sm);color:var(--text-2)}
  p.remember{display:flex;align-items:center;gap:var(--space-2);flex-wrap:wrap;padding:0;border:0;background:none}
  .field{display:grid;gap:var(--space-1)}
  .field.inline{display:flex;align-items:center;gap:var(--space-2)}
  textarea,select{font:inherit;font-size:var(--text-sm);padding:.35rem .45rem;border:1px solid var(--border);border-radius:var(--r-sm);background:var(--surface);color:var(--text-1)}
  textarea{resize:vertical;width:100%}
  fieldset{border:0;margin:0;padding:0}
  legend{float:left;margin-right:var(--space-2);color:var(--text-2)}
  .row{display:flex;flex-wrap:wrap;align-items:center;gap:var(--space-2)}
  blockquote{margin:0;padding-left:var(--space-2);border-left:2px solid var(--border);color:var(--text-1)}
  .problem{margin:0;color:var(--danger);font-size:var(--text-xs)}
</style>
