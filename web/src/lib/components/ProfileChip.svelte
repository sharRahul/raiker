<script lang="ts">
  import { leaveSurface } from "../dialogMotion";
  import { popoverFit } from "../popoverFit";
  /**
   * QUI-P02 — the profile chip on a composer: Careful or Standard, for this
   * conversation. It only narrows the owner's settings (see
   * `conversationProfile.ts`); its menu says what each choice means.
   *
   * When the account's approval mode is not "ask", the menu says so and points
   * at Permissions › Advanced, where that mode is set. Careful still asks: the
   * runtime lets a turn's `ask` override an automatic mode.
   *
   * Item 4 — the chip names the mode, the one safety control; the profile
   * follows the mode (see profileForMode).
   */
  import { onMount, untrack } from "svelte";
  import { api } from "../api";
  import { APPROVAL_MODES, type ApprovalMode } from "../approvalMode";
  import type { ConversationProfile } from "../conversationProfile";
  import { sandboxEnforced } from "../postures";
  import { popoverFocus } from "../popoverFocus";
  import Icon from "./Icon.svelte";

  let {
    profile = $bindable<ConversationProfile>("standard"),
    disabled = false,
    onchange,
  }: {
    profile?: ConversationProfile;
    disabled?: boolean;
    onchange?: (profile: ConversationProfile) => void;
  } = $props();

  let open = $state(false);
  let mode = $state<ApprovalMode | null>(null);
  let modeRead = $state(false);
  /*
   * The saved mode is a choice, not proof it is in force. Without an enforced
   * command sandbox the runtime asks before edits and commands alike, so the
   * chip says that instead of promising a sandbox (Permissions says the same).
   */
  let sandbox = $state<"checking" | "ready" | "missing" | "unknown">("checking");
  let root = $state<HTMLDivElement>();
  let trigger = $state<HTMLButtonElement>();

  onMount(() => {
    void (async () => {
      try {
        mode = (await api.composerApprovalMode()).approval_mode;
      } catch {
        mode = null;
      } finally {
        modeRead = true;
      }
    })();
    void (async () => {
      try {
        sandbox = sandboxEnforced(await api.commandSandbox()) ? "ready" : "missing";
      } catch {
        sandbox = "unknown";
      }
    })();
  });

  /*
   * B1 — one mode menu. The four approval modes come first; the conversation profile (Careful…) folds away under them.
   */
  const MODE_ORDER: readonly ApprovalMode[] = ["manual", "accept_edits", "sandbox", "dont_ask"];
  const MODE_MENU = MODE_ORDER.flatMap((id) => APPROVAL_MODES.filter((item) => item.mode === id));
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
  /*
   * Item 4 — the mode is the one safety control. Each mode carries the
   * conversation profile that matches its name: Ask first asks before
   * every change (Careful); the others follow your permissions plus the rules
   * you made with Allow with limits (Within limits, which is Standard when you
   * made none). Per-permission detail stays in Permissions.
   */
  function profileForMode(next: ApprovalMode): ConversationProfile {
    return next === "manual" ? "careful" : "within_limits";
  }
  $effect(() => {
    if (mode === null) return;
    const wanted = profileForMode(mode);
    if (untrack(() => profile) !== wanted) {
      profile = wanted;
      onchange?.(wanted);
    }
  });
  const SANDBOX_CHIP = {
    checking: "Checking sandbox…",
    ready: "Work in the sandbox",
    missing: "Ask first",
    unknown: "Sandbox not confirmed",
  } as const;
  const chipText = $derived(
    mode === "sandbox"
      ? SANDBOX_CHIP[sandbox]
      : MODE_MENU.find((item) => item.mode === mode)?.label ??
        (modeRead ? "Mode not confirmed" : "Checking mode…"),
  );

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
    aria-label={`How much Raiker does without asking: ${chipText}`}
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
    <div class="panel popover-enter" out:leaveSurface use:popoverFocus use:popoverFit role="dialog" aria-label="How much Raiker does without asking">
      <p class="lead">Mode</p>
      <div role="radiogroup" aria-label="Mode" class="choices">
        {#each MODE_MENU as option (option.mode)}
          <button
            type="button"
            role="radio"
            aria-checked={mode === option.mode}
            class="choice"
            class:chosen={mode === option.mode}
            disabled={saving || (option.mode === "sandbox" && sandbox === "missing" && mode !== "sandbox")}
            onclick={() => void chooseMode(option.mode)}
          >
            <span class="choice-head">
              <strong>{option.label}</strong>
              {#if mode === option.mode}<Icon name="check" size="sm" />{/if}
            </span>
            <span class="consequence">{option.detail}</span>
          </button>
        {/each}
      </div>
      {#if sandbox === "missing"}
        <p class="mode-note">The command sandbox is not set up, so Work in the sandbox asks first. <a href="#/settings?tab=security">Set it up</a></p>
      {:else if sandbox === "unknown"}
        <p class="mode-note">Raiker could not check the command sandbox. Without it, Work in the sandbox asks first.</p>
      {/if}
      {#if modeError}<p class="mode-note" role="alert">{modeError}</p>{/if}
      <p class="foot">Critical actions always ask. Per-permission detail is in <a href="#/permissions">Permissions</a>.</p>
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
  .lead {
    margin: 0;
    font-size: var(--text-xs);
    font-weight: 500;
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
  .choice:disabled {
    opacity: 0.6;
    cursor: not-allowed;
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
  .mode-note {
    color: var(--warn-text, var(--warn));
  }
</style>
