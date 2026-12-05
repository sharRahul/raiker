<script lang="ts">
  /**
   * 06 §2 — procedures drafted from a conversation, waiting for review.
   *
   * Each shows the turn it came from, the proposed text and the tools that
   * turn used. The owner edits it and publishes it as a skill, or rejects it.
   * A rejected draft is never installed. Publishing adds instructions only:
   * the tools are listed for reference and still ask as they do today.
   */
  import { api } from "../api";
  import type { SkillDraft } from "../generated/apiContract";
  import { failure } from "../errorCopy";
  import { ApiError } from "../api";

  let drafts = $state<SkillDraft[] | null>(null);
  let edits = $state<Record<string, { name: string; description: string; body: string }>>({});
  let busy = $state<string | null>(null);
  let notice = $state<string | null>(null);
  let problem = $state<string | null>(null);

  async function load(): Promise<void> {
    try {
      const listed = await api.listSkillDrafts();
      drafts = listed.drafts;
      edits = Object.fromEntries(
        listed.drafts.map((d) => [d.candidate_id, edits[d.candidate_id] ?? { name: d.name, description: d.description, body: d.body }]),
      );
    } catch (error) {
      problem = failure("Drafted skills did not load", "Nothing was changed.", "Refresh to try again.", error);
    }
  }

  $effect(() => { void load(); });

  async function decide(draft: SkillDraft, decision: "approved" | "rejected"): Promise<void> {
    busy = draft.candidate_id; notice = null; problem = null;
    const edit = edits[draft.candidate_id];
    try {
      await api.decideSkillDraft(draft.candidate_id, decision === "approved" && edit
        ? { decision, name: edit.name, description: edit.description, body: edit.body }
        : { decision });
      notice = decision === "approved"
        ? `Published “${edit?.name ?? draft.name}” in Skills. It grants no tool.`
        : "Rejected. It was not installed.";
      await load();
    } catch (error) {
      const code = error instanceof ApiError ? error.reasonCode : null;
      problem = code === "skill_name_taken"
        ? "A skill with that name already exists. Choose another name."
        : code === "skill_draft_secret_like"
          ? "Not published: the text looks like it holds a key or password."
          : code === "skill_invalid_name"
            ? "A skill name uses lowercase letters, numbers, dots, dashes or underscores."
            : failure("The decision was not saved", "The draft is still waiting.", "Try again.", error);
    } finally { busy = null; }
  }
</script>

{#if drafts && drafts.length}
  <section class="memory-section" aria-labelledby="skill-drafts-head">
    <div class="section-head"><h3 id="skill-drafts-head">Drafted skills</h3><span>{drafts.length}</span></div>
    {#each drafts as draft (draft.candidate_id)}
      {@const edit = edits[draft.candidate_id]}
      <article class="memory-card pending">
        {#if edit}
          <label>Name <input bind:value={edit.name} maxlength="64" /></label>
          <label>When to use it <input bind:value={edit.description} maxlength="1024" /></label>
          <label>Procedure <textarea rows="6" bind:value={edit.body}></textarea></label>
        {/if}
        <p class="meta">
          From a conversation{#if draft.session_id} · <a href={`#/chat?session=${encodeURIComponent(draft.session_id)}`}>open it</a>{/if}
          {#if draft.suggested_tools.length} · used {draft.suggested_tools.join(", ")}{/if}
        </p>
        <div class="actions">
          <button type="button" class="btn btn-soft btn-sm" disabled={busy !== null} onclick={() => void decide(draft, "approved")}>Publish as skill</button>
          <button type="button" class="btn btn-ghost btn-sm" disabled={busy !== null} onclick={() => void decide(draft, "rejected")}>Reject</button>
        </div>
      </article>
    {/each}
  </section>
{/if}
{#if notice}<p class="note" role="status">{notice}</p>{/if}
{#if problem}<p class="problem" role="alert">{problem}</p>{/if}

<style>
  label{display:grid;gap:var(--space-1);font-size:var(--text-sm);color:var(--text-1)}
  .meta{margin:0;color:var(--text-2);font-size:var(--text-sm)}
  .actions{display:flex;gap:var(--space-2)}
  .note{color:var(--text-2);font-size:var(--text-sm)}
  .problem{color:var(--danger);font-size:var(--text-xs)}
</style>
