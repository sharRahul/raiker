<script lang="ts">
  /**
   * QUI-P02 — the profile chip on a composer: Careful or Standard, for this
   * conversation. It only narrows the owner's settings (see
   * `conversationProfile.ts`); its menu says what each choice means.
   *
   * When the account's approval mode is not "ask", the menu says so and points
   * at Permissions › Advanced, where that mode is set. Careful still asks: the
   * runtime lets a turn's `ask` override an automatic mode.
   *
   * RU-09 — on Standard the chip names the owner's posture (*Ask first*, *Work
   * in the sandbox*, *Read-only*), the word first run just used, rather than a
   * second answer to the same question. A mix of modes keeps *Standard*.
   */
  import { onMount } from "svelte";
  import { api } from "../api";
  import { APPROVAL_MODES, type ApprovalMode } from "../approvalMode";
  import { CONVERSATION_PROFILES, profileLabel, type ConversationProfile } from "../conversationProfile";
  import { POSTURES, currentPosture, type PostureId } from "../postures";
  import Icon from "./Icon.svelte";

  let {
    profile = $bindable<ConversationProfile>("standard"),
    disabled = false,
    placement = "up",
    onchange,
  }: {
    profile?: ConversationProfile;
    disabled?: boolean;
    /** Which way the menu opens: up from a composer at the bottom, down from one at the top. */
    placement?: "up" | "down";
    onchange?: (profile: ConversationProfile) => void;
  } = $props();

  let open = $state(false);
  let mode = $state<ApprovalMode | null>(null);
  let posture = $state<PostureId | "custom">("custom");
  let root = $state<HTMLDivElement>();
  let trigger = $state<HTMLButtonElement>();

  onMount(() => {
    void (async () => {
      try {
        mode = (await api.composerApprovalMode()).approval_mode;
      } catch {
        mode = null;
      }
    })();
    void (async () => {
      try {
        posture = currentPosture(await api.capabilityGates());
      } catch {
        posture = "custom";
      }
    })();
  });

  /*
   * B1 — one mode menu. The four approval modes come first, in the words Claude
   * Code uses; the conversation profile (Careful…) folds away under them.
   */
  const MODE_MENU: ReadonlyArray<{ mode: ApprovalMode; label: string }> = [
    { mode: "manual", label: "Ask before changes" },
    { mode: "accept_edits", label: "Accept edits" },
    { mode: "sandbox", label: "Work in the sandbox" },
    { mode: "dont_ask", label: "Unattended" },
  ];
  let saving = $state(false);
  let modeError = $state<string | null>(null);

  async function chooseMode(next: ApprovalMode) {
    if (saving || next === mode) return;
    saving = true;
    modeError = null;
    try {
      mode = (await api.setComposerApprovalMode(next)).approval_mode;
      open = false;
      trigger?.focus();
    } catch {
      modeError = "That mode could not be saved. Try again.";
    } finally {
      saving = false;
    }
  }
  /* Work in the sandbox is a posture only with the sandbox approval mode (as Permissions reads it). */
  const postureLabel = $derived.by(() => {
    // Accept edits is a mode, not a posture: say it, or the chip would claim
    // "Ask first" while file edits go ahead.
    if (mode === "accept_edits") return "Accept edits";
    if (mode === "dont_ask") return "Unattended";
    // Live finding: after choosing Ask before changes with the sandbox posture
    // still set, the chip fell back to "Standard". Name the mode chosen instead.
    if (posture === "sandbox" && mode !== "sandbox") return MODE_MENU.find((item) => item.mode === mode)?.label ?? null;
    return POSTURES.find((item) => item.id === posture)?.label ?? null;
  });
  const chipText = $derived(profile === "standard" && postureLabel !== null ? postureLabel : profileLabel(profile));
  const chipAria = $derived(
    profile === "standard" && postureLabel !== null ? `Standard (${postureLabel})` : profileLabel(profile),
  );

  function choose(next: ConversationProfile) {
    profile = next;
    onchange?.(next);
    open = false;
    trigger?.focus();
  }

  $effect(() => {
    if (!open) return;
    const onPointerDown = (event: PointerEvent) => {
      if (root !== undefined && !root.contains(event.target as Node)) open = false;
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        open = false;
        trigger?.focus();
      }
    };
    window.addEventListener("pointerdown", onPointerDown);
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("pointerdown", onPointerDown);
      window.removeEventListener("keydown", onKey);
    };
  });
</script>

<div class="profile" bind:this={root}>
  <button
    type="button"
    class="chip"
    class:careful={profile === "careful"}
    aria-expanded={open}
    aria-haspopup="dialog"
    aria-label={`How much Raiker does without asking: ${chipAria}`}
    title="How much Raiker does without asking, in this conversation"
    {disabled}
    bind:this={trigger}
    onclick={() => (open = !open)}
  >
    <Icon name="shield" size="sm" />
    <span>{chipText}</span>
    <Icon name="chevron-down" size="sm" />
  </button>

  {#if open}
    <div class="panel motion-enter" class:down={placement === "down"} role="dialog" aria-label="How much Raiker does without asking">
      <p class="lead">Mode</p>
      <div role="radiogroup" aria-label="Mode" class="choices">
        {#each MODE_MENU as option (option.mode)}
          <button
            type="button"
            role="radio"
            aria-checked={mode === option.mode}
            class="choice"
            class:chosen={mode === option.mode}
            disabled={saving}
            onclick={() => void chooseMode(option.mode)}
          >
            <span class="choice-head">
              <strong>{option.label}</strong>
              {#if mode === option.mode}<Icon name="check" size="sm" />{/if}
            </span>
            <span class="consequence">{APPROVAL_MODES.find((item) => item.mode === option.mode)?.detail}</span>
          </button>
        {/each}
      </div>
      {#if modeError}<p class="mode-note" role="alert">{modeError}</p>{/if}
      <details class="this-chat" open={profile !== "standard"}>
        <summary>In this conversation: {profileLabel(profile)}</summary>
        <div role="radiogroup" aria-label="Profile" class="choices">
          {#each CONVERSATION_PROFILES as option (option.id)}
            <button
              type="button"
              role="radio"
              aria-checked={profile === option.id}
              class="choice"
              class:chosen={profile === option.id}
              onclick={() => choose(option.id)}
            >
              <span class="choice-head">
                <strong>{option.label}</strong>
                {#if profile === option.id}<Icon name="check" size="sm" />{/if}
              </span>
              <span class="consequence">{option.consequence}</span>
            </button>
          {/each}
        </div>
      </details>
      <p class="foot">The mode applies to every conversation; a profile can only make this one ask more. Critical actions always ask.</p>
    </div>
  {/if}
</div>

<style>
  .profile {
    position: relative;
    display: inline-flex;
  }
  .chip {
    display: inline-flex;
    align-items: center;
    gap: 0.3rem;
    min-height: 28px;
    padding: 0.25rem 0.55rem;
    border: 1px solid var(--border);
    border-radius: var(--r-pill);
    background: var(--surface);
    color: var(--text-2);
    font: inherit;
    font-size: var(--text-xs);
    white-space: nowrap;
    cursor: pointer;
  }
  .chip:hover {
    color: var(--text-1);
    background: var(--sunken);
  }
  .chip.careful {
    border-color: var(--accent-border);
    color: var(--accent);
  }
  .panel {
    position: absolute;
    bottom: calc(100% + 6px);
    left: 0;
    z-index: var(--z-popover);
    width: min(21rem, 78vw);
    display: grid;
    gap: var(--space-2);
    padding: var(--space-3);
    border: 1px solid var(--border);
    border-radius: var(--r-md);
    background: var(--raised);
    box-shadow: var(--shadow-2);
  }
  .panel.down {
    bottom: auto;
    top: calc(100% + 6px);
  }
  .lead {
    margin: 0;
    font-size: var(--text-xs);
    font-weight: 650;
    color: var(--text-1);
  }
  .choices {
    display: grid;
    gap: 0.3rem;
  }
  .choice {
    display: grid;
    gap: 0.15rem;
    text-align: left;
    padding: 0.45rem 0.55rem;
    border: 1px solid var(--border);
    border-radius: var(--r-sm);
    background: var(--surface);
    color: var(--text-2);
    font: inherit;
    cursor: pointer;
  }
  .choice.chosen {
    border-color: var(--accent-border);
    background: var(--accent-soft);
  }
  .choice-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    color: var(--text-1);
    font-size: var(--text-sm);
  }
  .consequence,
  .mode-note,
  .foot {
    margin: 0;
    font-size: var(--text-xs);
    color: var(--text-3);
  }
  .this-chat summary {
    cursor: pointer;
    font-size: var(--text-xs);
    color: var(--text-2);
    margin-bottom: 0.3rem;
  }
  .mode-note {
    color: var(--warn-text, var(--warn));
  }
</style>
