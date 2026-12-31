<script lang="ts">
  /**
   * The answers to an approval, as one numbered list, the same in a
   * conversation, in Build and on Approvals:
   *
   *   Yes, just this once
   *   Yes, and don't ask again … (only what the server offers for this action)
   *   No
   *   No, and tell Raiker what to do instead
   *
   * What each one permits is decided by the server, not here. A standing
   * "don't ask again" is offered only for one command's first words, one
   * website or one connected tool, as read by the server from this approval;
   * the conversation one only for a command that reads back as exact words. The
   * decision is recorded first and the rule is kept next, before the turn
   * continues, so a refused rule never loses the decision and the same action
   * does not ask again in between.
   *
   * While focus is in the list, its numbers pick, Escape says no, and A, D and
   * E still approve, decline and edit.
   */
  import { ApiError } from "../api";
  import type { ApprovalView } from "../apiTypes";
  import { GRANT_HOURS, grantableCommand } from "../commandGrant";
  import { contract } from "../generated/apiContract";
  import type { AlwaysAllowOffer, LimitRuleLimits } from "../generated/apiContract";
  import { alwaysAllowSubject, limitRuleReason } from "../limitRules";
  import { announcePermissionsChanged } from "../permissionSync";
  import type { DecideOptions } from "../approvalDecision";
  import ChoiceList, { type Choice } from "./ChoiceList.svelte";
  import LimitRuleForm from "./LimitRuleForm.svelte";
  import TellInstead from "./TellInstead.svelte";

  let {
    approvalId,
    view,
    yes = "Yes, just this once",
    recordOnly = false,
    canTell = true,
    busy = false,
    disabled = false,
    decide,
    onedit = null,
    onnote,
  }: {
    approvalId: string;
    /** The approval's own record; without it only yes and no are offered. */
    view: ApprovalView | null;
    yes?: string;
    /** Saying yes records the decision and runs nothing. */
    recordOnly?: boolean;
    /** A turn is parked on this decision, so there is someone to tell. */
    canTell?: boolean;
    busy?: boolean;
    disabled?: boolean;
    /** Record the decision; true once it is recorded. */
    decide: (approve: boolean, options?: DecideOptions) => Promise<boolean>;
    onedit?: (() => void) | null;
    /** What became of a rule, in a sentence. */
    onnote?: (note: string) => void;
  } = $props();

  let telling = $state(false);
  let limiting = $state(false);
  let offer = $state<AlwaysAllowOffer | null>(null);
  // Whether a rule can cover this turn is the server's answer: offer none before it.
  let asked = $state(false);
  const waiting = $derived(view !== null && view.status === "pending" && !view.critical);
  const grantWords = $derived(waiting && view !== null ? grantableCommand(view) : null);
  const closed = $derived(busy || disabled);

  $effect(() => {
    asked = false;
    if (!waiting) { offer = null; return; }
    let live = true;
    contract.alwaysAllowOffer(approvalId).then(
      (answer) => { if (live) { offer = answer; asked = true; } },
      () => { if (live) asked = true; },
    );
    return () => { live = false; };
  });

  const choices = $derived.by<Choice[]>(() => {
    const list: Choice[] = [
      { id: "yes", label: yes, letter: "a", detail: recordOnly ? "Recorded only. Raiker does not run this one." : undefined },
    ];
    if (grantWords !== null) {
      list.push({ id: "conversation", label: "Yes, and don't ask again in this conversation for", code: grantWords.join(" "), detail: `For ${GRANT_HOURS} hours, up to 100 times.` });
    }
    if (offer?.kind && offer.rules_apply) {
      list.push({ id: "always", label: "Yes, and don't ask again for", code: alwaysAllowSubject(offer), detail: "Until you turn it off in Settings → Security." });
    }
    list.push({ id: "no", label: "No", letter: "d" });
    if (canTell) list.push({ id: "tell", label: "No, and tell Raiker what to do instead" });
    return list;
  });

  function because(error: unknown): string {
    return `Allowed once. ${limitRuleReason(error instanceof ApiError ? error.reasonCode : null)}`;
  }

  async function always() {
    const subject = offer ? alwaysAllowSubject(offer) : "";
    await decide(true, {
      kept: async () => {
        try {
          await contract.createAlwaysAllow(approvalId);
          onnote?.(`Allowed. “${subject}” now runs without asking, until you turn it off in Security.`);
          announcePermissionsChanged("rules");
        } catch (error) {
          onnote?.(because(error));
        }
      },
    });
  }

  async function withLimits(limits: LimitRuleLimits) {
    const allowed = await decide(true, {
      kept: async () => {
        try {
          const made = await contract.createLimitRule(approvalId, { limits });
          onnote?.(`Allowed. ${made.grant.limits_words.slice(0, 3).join(" · ")}.`);
          announcePermissionsChanged("rules");
        } catch (error) {
          onnote?.(because(error));
        }
      },
    });
    if (allowed) limiting = false;
  }

  /** RU-07 — this exact command, for this conversation, as a rule the owner can turn off. */
  async function inConversation() {
    if (grantWords === null) return;
    const words = grantWords.join(" ");
    await decide(true, {
      kept: async () => {
        try {
          await contract.createLimitRule(approvalId, {
            limits: { scope: "conversation", max_uses: 100, expires_hours: GRANT_HOURS },
            this_command: true,
          });
          onnote?.(`Allowed. “${words}” runs without asking in this conversation for ${GRANT_HOURS} hours.`);
          announcePermissionsChanged("rules");
        } catch (error) {
          onnote?.(because(error));
        }
      },
    });
  }

  function pick(id: string) {
    if (closed) return;
    if (id === "yes") void decide(true);
    else if (id === "conversation") void inConversation();
    else if (id === "always") void always();
    else if (id === "no") void decide(false);
    else telling = true;
  }

  function onkeydown(event: KeyboardEvent) {
    if (closed || telling || limiting || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey || event.repeat) return;
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      void decide(false);
    } else if (event.key.toLowerCase() === "e" && onedit) {
      event.preventDefault();
      onedit();
    }
  }
</script>

<!-- svelte-ignore a11y_no_static_element_interactions -->
<div class="decision-choices" {onkeydown}>
  {#if telling}
    <TellInstead id={`tell-${approvalId}`} send="Decline and send" {busy}
      onsend={(text) => void decide(false, { feedback: text })} oncancel={() => (telling = false)} />
  {:else if limiting}
    <LimitRuleForm {approvalId} busy={closed} onallow={(limits) => void withLimits(limits)} oncancel={() => (limiting = false)} />
  {:else}
    <ChoiceList label="Your decision" {choices} disabled={closed} onpick={pick} />
    {#if onedit || waiting}
      <div class="more">
        {#if onedit}
          <button type="button" class="btn btn-ghost btn-sm" aria-keyshortcuts="E" disabled={closed} onclick={onedit}>Edit first</button>
        {/if}
        {#if waiting && asked && offer?.rules_apply !== false}
          <button type="button" class="btn btn-ghost btn-sm" disabled={closed} onclick={() => (limiting = true)}>Allow for this task…</button>
        {/if}
      </div>
    {/if}
  {/if}
</div>

<style>
  .decision-choices { display: grid; gap: var(--space-2); }
  .more { display: flex; flex-wrap: wrap; gap: var(--space-1); }
</style>
