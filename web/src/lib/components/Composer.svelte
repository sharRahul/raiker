<script lang="ts">
  import { atomicTokenBefore, caretAcrossChip, caretOutOfChip, composerMarkup } from "../composerMarkup";
  import { DraftUndo } from "../composerUndo";
  import { untrack } from "svelte";
  /**
   * The composer frame, once.
   *
   * Chat and Build each carried their own copy of this markup and roughly
   * thirty CSS selectors for it, and the two copies had already drifted: one
   * styled `.prompt-input`, the other `.composer-card textarea`; one let
   * `.bar-left` wrap and the other did not; the compact rules that keep the
   * model control legible below 1024px existed in Chat and nowhere else. None
   * of that is visible in review, and all of it is visible as two pages that
   * are *almost* the same shape.
   *
   * So the frame lives here and the controls stay with the view that owns them.
   * This component decides the card, the input, the two-row bar and every
   * breakpoint; a view decides what goes in `left`, `right` and `above`, which
   * is the part that genuinely differs — Build has a mode picker and a
   * repository, while Design exposes a compact image workflow.
   *
   * 2026-11-07 — the frame is a floating glass capsule (owner decision, 03
   * Composer control deck): a translucent, blurred card with margins that the
   * work above can pass beneath, solid where blur is unavailable or reduced
   * transparency is asked for. The input grows to five lines first (`promptCapPx`).
   *
   * 2026-12-30 — it rests as one slim line (owner decision): `+`, the prompt and
   * the microphone, with where the message goes, the mode and the model in small
   * text underneath. A click, Tab or a first letter opens the whole composer, and
   * it rests again when the owner leaves it with nothing in it.
   *
   * 2026-12-31 — it also rests as soon as a message is sent (owner's request):
   * the answer has the room, and Pause and Stop sit on the slim line.
   */
  import type { Snippet } from "svelte";
  import type { HTMLTextareaAttributes } from "svelte/elements";
  import { promptCapPx } from "../composerCommands";

  interface Props {
    /** The draft. Bindable: the view owns the text, this owns the box. */
    value: string;
    /** Names the group for a screen reader — "Message composer", "Build composer". */
    ariaLabel: string;
    /** An extra class on the card, so a surface with genuinely more controls
     *  can override a compact rule without reaching into `.composer-card`
     *  globally. Build carries six controls on the left where Chat has four,
     *  and needs them to wrap where Chat's must not. */
    cardClass?: string;
    /** Distinct per surface so two composers on one page cannot collide. */
    inputId: string;
    /** Visible-to-assistive-tech label for the textarea itself. */
    inputLabel?: string;
    /** Anything the textarea needs that this component does not decide: the
     *  placeholder, `disabled`, and the view's own key and selection handlers. */
    inputProps?: HTMLTextareaAttributes;
    /** The textarea element, for views that focus or measure it. */
    inputEl?: HTMLTextAreaElement | undefined;
    /** True while a file is being dragged over the card. */
    dropActive?: boolean;
    /** Drag handlers from the view's drop store, applied to the card. */
    dropHandlers?: Record<string, (event: DragEvent) => void>;
    onsubmit: () => void;
    /** Chips, readiness strips, slash menus — anything above the input. */
    above?: Snippet;
    /** The attach panel, which opens between the input and the bar. */
    below?: Snippet;
    /** A row of its own while a turn is running, for stop and steer. */
    turn?: Snippet;
    /** Whether that row is showing. Separate from `turn` because a snippet is
     *  always *provided*; without this the bar renders empty — a stray rule
     *  across the card whenever nothing is running. */
    turnActive?: boolean;
    left: Snippet;
    right: Snippet;
    /** Between the bar and the hint: a live-region line about *this* turn —
     *  which project it will run in, or why send is disabled. Its own slot
     *  rather than part of `hint`, because a status message is a block element
     *  with a `role` and the hint is one right-aligned line of key names. */
    footer?: Snippet;
    hint?: Snippet;
    /** A context guardrail sentence; the card turns amber while it is set. */
    contextWarning?: string | null;
    /** What a drop adds, said inside the dashed drop zone. */
    dropLabel?: string;
    /** Placed in the page's column rather than docked under a thread. */
    inPage?: boolean;
    /** Mark `/command` and `@mention` tokens behind the text as they are typed. */
    highlightReferences?: boolean;
    /** Where Enter sends what is written, shown only while there is a draft. */
    sendTarget?: string;
    /** Faint text after the draft that Tab (or → at the end) accepts. */
    suggestion?: string;
    /** Something is in progress here (a file, an open panel, dictation), so the
     *  composer must not rest and hide it. A draft already keeps it open; a
     *  running turn does not. */
    keepOpen?: boolean;
  }

  let {
    value = $bindable(),
    ariaLabel,
    cardClass = "",
    inputId,
    inputLabel = "Prompt",
    inputProps = {},
    inputEl = $bindable(undefined),
    dropActive = false,
    dropHandlers = {},
    onsubmit,
    above,
    below,
    turn,
    turnActive = false,
    left,
    right,
    footer,
    hint,
    contextWarning = null,
    dropLabel = "Drop documents, data files or images here to add them as context",
    inPage = false,
    highlightReferences = true,
    suggestion = "",
    sendTarget = "",
    keepOpen = false,
  }: Props = $props();

  // ── Resting and open ────────────────────────────────────────────────
  let cardEl: HTMLDivElement | undefined = $state();
  /** The owner is using the composer: they clicked in it or tabbed to it. */
  let engaged = $state(false);
  const resting = $derived(
    !engaged && !keepOpen && !dropActive && contextWarning === null && (value ?? "") === "",
  );
  // Plain variables: they order events and never draw anything.
  let pressing = false;
  let tabbing = false;

  /** Opening on the press would move the button from under the pointer before
   *  its click lands, so a press opens on `click` and only Tab opens on focus. */
  function onCardFocus() {
    if (tabbing) engaged = true;
  }

  function restUnlessInside() {
    if (!cardEl?.contains(document.activeElement)) engaged = false;
  }

  /** Focus went to something else by keyboard or script. A menu that closes
   *  drops focus on the page itself, and that is not leaving. */
  function onCardBlur() {
    setTimeout(() => {
      if (!pressing && document.activeElement !== document.body) restUnlessInside();
    }, 0);
  }

  function onWindowPress(event: PointerEvent) {
    tabbing = false;
    pressing = !(event.target instanceof Node && cardEl?.contains(event.target));
  }

  /** The same care on the way out: what was pressed outside must get its click
   *  before the page closes up around it. */
  function onWindowRelease() {
    if (!pressing) return;
    setTimeout(() => {
      pressing = false;
      restUnlessInside();
    }, 0);
  }

  function onCardClick(event: MouseEvent) {
    const wasResting = resting;
    // Stop and Pause act on the turn; they are not a wish to write.
    if (wasResting && event.target instanceof Element && event.target.closest(".send")) return;
    engaged = true;
    if (turnActive && event.target === inputEl) wantedWhileRunning = true;
    // Anywhere on the resting line is the prompt, as it looks.
    if (wasResting && event.target instanceof Element && !event.target.closest("button, a, input, select, label, summary")) inputEl?.focus();
  }

  // Opening makes the box taller. At the foot of a scrolled page that pushed
  // its buttons, and the menu just opened from one, below the screen.
  $effect(() => {
    if (engaged && !resting) cardEl?.scrollIntoView?.({ block: "nearest" });
  });

  // A finished turn leaves an answer to read: rest, and keep the caret, so the
  // next letter opens it again. A menu or panel being used here is left alone,
  // and so is a box they clicked into while the answer was being written.
  let wasRunning = false;
  let wantedWhileRunning = false;
  $effect(() => {
    const running = turnActive;
    untrack(() => {
      if (wasRunning && !running) {
        const at = document.activeElement;
        if (!cardEl?.contains(at) || (at === inputEl && !wantedWhileRunning)) engaged = false;
      } else if (running && !wasRunning) engaged = false;
      if (running !== wasRunning) wantedWhileRunning = false;
      wasRunning = running;
    });
  });

  let capped = $state(false);
  let backdropEl: HTMLDivElement | undefined = $state();
  // The ghost shows only while the caret sits at the very end of the draft.
  let caretAtEnd = $state(true);
  const ghostText = $derived(highlightReferences && caretAtEnd ? (suggestion ?? "") : "");
  const marked = $derived(highlightReferences ? composerMarkup(value ?? "", ghostText) : "");

  function trackCaret() {
    if (inputEl) caretAtEnd = inputEl.selectionStart === inputEl.value.length && inputEl.selectionEnd === inputEl.value.length;
  }

  // Undo for what the view (not the owner's typing) puts in the draft.
  const draftUndo = new DraftUndo();
  // A draft restored when the composer mounts is where undo starts, not a change.
  let lastSeen = untrack(() => value ?? "");
  let lastTyped: string | null = null;
  $effect.pre(() => {
    const now = value ?? "";
    if (now === lastSeen) return;
    if (now !== lastTyped) {
      draftUndo.record(lastSeen, now);
      lastTyped = null;
      // The page emptied the box, not the owner: what was written has been sent.
      if (now === "") engaged = false;
    }
    lastSeen = now;
  });
  function noteTyped() {
    lastTyped = inputEl?.value ?? null;
    draftUndo.typed();
  }
  /** A finished reference behaves as one piece: Backspace removes all of it. */
  function atomicBackspace(event: KeyboardEvent) {
    if (!highlightReferences || event.key !== "Backspace" || event.isComposing) return;
    if (event.ctrlKey || event.metaKey || event.altKey || event.shiftKey || !inputEl) return;
    if (inputEl.selectionStart !== inputEl.selectionEnd) return;
    const span = atomicTokenBefore(inputEl.value, inputEl.selectionStart ?? 0);
    if (span === null) return;
    event.preventDefault();
    inputEl.setSelectionRange(span.start, span.end);
    // execCommand keeps it on the undo stack, so Ctrl+Z puts the token back.
    if (!(typeof document.execCommand === "function" && document.execCommand("delete"))) {
      const text = inputEl.value;
      value = text.slice(0, span.start) + text.slice(span.end);
    }
  }

  /** ← and → cross a chip in one press; Shift extends the selection across it. */
  function chipArrows(event: KeyboardEvent) {
    if (!highlightReferences || event.isComposing || event.ctrlKey || event.metaKey || event.altKey || !inputEl) return;
    if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
    const direction = event.key === "ArrowLeft" ? -1 : 1;
    const { selectionStart: start, selectionEnd: end, selectionDirection } = inputEl;
    if (start === null || end === null) return;
    if (!event.shiftKey && start !== end) return;
    const backward = selectionDirection === "backward";
    const anchor = backward ? end : start;
    const focus = event.shiftKey ? (backward ? start : end) : start;
    const target = caretAcrossChip(inputEl.value, focus, direction);
    if (target === null) return;
    event.preventDefault();
    if (!event.shiftKey) inputEl.setSelectionRange(target, target);
    else if (target < anchor) inputEl.setSelectionRange(target, anchor, "backward");
    else inputEl.setSelectionRange(anchor, target, "forward");
    trackCaret();
  }

  /** A click inside a chip puts the caret at its nearer edge, never mid-token. */
  function snapOutOfChip() {
    if (!highlightReferences || !inputEl || inputEl.selectionStart !== inputEl.selectionEnd) return;
    const target = caretOutOfChip(inputEl.value, inputEl.selectionStart ?? 0);
    if (target !== null) inputEl.setSelectionRange(target, target);
  }

  function undoKeys(event: KeyboardEvent) {
    if (!(event.ctrlKey || event.metaKey) || event.altKey || event.isComposing) return;
    const key = event.key.toLowerCase();
    const redo = (key === "z" && event.shiftKey) || (key === "y" && !event.shiftKey);
    if (key !== "z" && !redo) return;
    const restored = redo ? draftUndo.redo(value ?? "") : draftUndo.undo(value ?? "");
    if (restored === null) return;
    event.preventDefault();
    event.stopImmediatePropagation();
    // Restoring is not a new change to record.
    lastSeen = restored;
    value = restored;
  }

  // Listeners of its own, so a view's `inputProps` handlers never replace them.
  // Capture on keydown: the ghost is taken before a view's Tab handling sees it.
  $effect(() => {
    const el = inputEl;
    if (!el) return;
    const events = ["keyup", "click", "select", "input", "focus"] as const;
    for (const name of events) el.addEventListener(name, trackCaret);
    el.addEventListener("keydown", acceptGhost, { capture: true });
    el.addEventListener("keydown", undoKeys, { capture: true });
    el.addEventListener("keydown", atomicBackspace, { capture: true });
    el.addEventListener("keydown", chipArrows, { capture: true });
    el.addEventListener("mouseup", snapOutOfChip);
    el.addEventListener("input", noteTyped, { capture: true });
    return () => {
      for (const name of events) el.removeEventListener(name, trackCaret);
      el.removeEventListener("keydown", acceptGhost, { capture: true });
      el.removeEventListener("keydown", undoKeys, { capture: true });
      el.removeEventListener("keydown", atomicBackspace, { capture: true });
      el.removeEventListener("keydown", chipArrows, { capture: true });
      el.removeEventListener("mouseup", snapOutOfChip);
      el.removeEventListener("input", noteTyped, { capture: true });
    };
  });

  /** Tab, or → at the end, takes the ghost completion; anything else leaves it. */
  function acceptGhost(event: KeyboardEvent) {
    if (ghostText === "" || event.isComposing || event.shiftKey || event.altKey || event.ctrlKey || event.metaKey) return;
    if (event.key !== "Tab" && event.key !== "ArrowRight") return;
    if (!inputEl) return;
    event.preventDefault();
    event.stopImmediatePropagation();
    inputEl.focus();
    // execCommand keeps the insertion on the undo stack; fall back to a plain set.
    if (!(typeof document.execCommand === "function" && document.execCommand("insertText", false, ghostText))) {
      value = (value ?? "") + ghostText;
    }
  }

  function syncScroll() {
    if (backdropEl && inputEl) backdropEl.scrollTop = inputEl.scrollTop;
  }

  // Re-measure on draft changes, including restored or programmatically populated drafts.
  $effect(() => {
    if (!inputEl || typeof value !== "string") return;
    // At rest the prompt is one line, whatever it would measure.
    if (resting) { capped = false; return; }
    const cap = promptCapPx(inputEl);
    inputEl.style.maxHeight = `${cap}px`;
    // Measure at natural height, then put the old height back before setting
    // the new one, so the CSS transition has two lengths to move between
    // (from `auto` it would snap).
    const before = inputEl.style.height;
    inputEl.style.height = "auto";
    const natural = inputEl.scrollHeight;
    inputEl.style.height = before;
    void inputEl.offsetHeight;
    inputEl.style.height = `${Math.min(natural, cap)}px`;
    capped = natural > cap;
    syncScroll();
  });
</script>

<svelte:window
  onpointerdowncapture={onWindowPress}
  onpointerupcapture={onWindowRelease}
  onpointercancelcapture={onWindowRelease}
  onkeydowncapture={(event) => (tabbing = event.key === "Tab")}
/>

<form
  class="composer"
  class:in-page={inPage}
  class:resting
  class:working={turnActive}
  onsubmit={(event) => {
    event.preventDefault();
    onsubmit();
  }}
>
  <!-- The click only opens what focus and typing open too; it is not the way in. -->
  <div
    class="composer-card {cardClass}"
    role="group"
    bind:this={cardEl}
    onfocusin={onCardFocus}
    onfocusout={onCardBlur}
    onclick={onCardClick}
    aria-label={ariaLabel}
    class:drop-active={dropActive}
    class:context-warn={contextWarning !== null}
    class:running={turnActive}
    {...dropHandlers}
  >
    <div class="composer-above">{@render above?.()}</div>

    {#if dropActive}
      <!-- A drop is a place, not an invisible listener: the zone says what it takes. -->
      <div class="drop-zone" role="status"><span>{dropLabel}</span></div>
    {/if}

    <label for={inputId} class="sr-only">{inputLabel}</label>
    <div class="composer-upper" class:capped>
      {#if highlightReferences}
        <!-- Behind the text, never over it: the same characters, invisible,
             with reference tokens tinted. It scrolls with the textarea. -->
        <!-- eslint-disable-next-line svelte/no-at-html-tags -->
        <div class="prompt-backdrop" aria-hidden="true" bind:this={backdropEl}>{@html marked}</div>
      {/if}
      <textarea
        id={inputId}
        class="prompt-input"
        bind:this={inputEl}
        bind:value
        rows="2"
        spellcheck="true"
        lang="en-US"
        onscroll={syncScroll}
        {...inputProps}
      ></textarea>
    </div>

    <div class="composer-below">{@render below?.()}</div>

    {#if turnActive && turn}
      <!-- While a turn is running the composer's job changes: it is no longer
           where the next question is written, it is where this one is stopped
           or corrected. -->
      <div class="composer-bar turn-bar">{@render turn()}</div>
    {/if}

    <div class="composer-bar">
      <div class="bar-left">{@render left()}</div>
      <div class="bar-right">{@render right()}</div>
    </div>

    {#if contextWarning !== null}
      <p class="context-warning" role="status"><span aria-hidden="true">⚠</span> {contextWarning}</p>
    {/if}

    <!-- 2026-12-13 — where the message goes and what Enter does share one
         row: left and right of the same line, not two lines stacked. -->
    <div class="composer-foot">
      {@render footer?.()}

      <!-- One status at a time under the bar: a guardrail sentence replaces the
           key hint rather than stacking another line under it. -->
      {#if hint && contextWarning === null}<p class="shortcut-hint">{@render hint()}</p>
      {:else if sendTarget !== "" && contextWarning === null && (value ?? "").trim() !== ""}
        <p class="shortcut-hint send-target" data-testid="send-target">{sendTarget}</p>
      {/if}
    </div>
  </div>
</form>

<style>
  .composer {
    position: relative;
    z-index: 2;
    padding-top: var(--space-1);
    /* The capsule floats, but the page already leaves room under it. Adding more
       left 40px of nothing below, so it borrows back a little instead. */
    margin-bottom: calc(-1 * var(--space-2));
    /* The page already has side margins; adding more made this narrower than
       Home's in a small window. */
    width: min(100%, var(--conversation-measure));
    margin-inline: auto;
    background: transparent;
    container: composer / inline-size;
  }
  /* In the page's own column (Home) rather than on the floor of a thread: the
     column already has the margins, and the room for a pop-up is below. */
  .composer.in-page { width: 100%; padding: 0; margin-bottom: 0; }
  /* A phone on its side: the page leaves no room under it to borrow. */
  :global(:root[data-tight]) .composer { margin-bottom: 0; }
  .in-page :global(.composer-bar :is(.menu, .panel, .inspector, .model-menu)) {
    --menu-origin: top left;
    top: calc(100% + 6px);
    bottom: auto;
  }
  .composer-card {
    position: relative;
    /* A stacking context for the glass layer below, without a containing
       block: `backdrop-filter` on the card itself would make every
       `position: fixed` menu inside it (the phone bottom sheets) position
       against the card instead of the viewport. */
    isolation: isolate;
    /* A clearer edge against the workspace in dark (2026-11-07). */
    border: 1px solid var(--composer-edge);
    border-radius: var(--r-xl);
    background: transparent;
    box-shadow: var(--shadow-2);
    transition: border-color 120ms ease, box-shadow 120ms ease;
    /* Even padding all round: a tighter bottom makes the control bar look
       cropped against the card edge. */
    padding: var(--space-4);
    display: flex;
    flex-direction: column;
    gap: 0.5rem;
  }
  /* Typing is the primary act on every page that has one of these, so the card
     lifts while it has focus instead of only changing a border by one shade. */
  .composer-card:focus-within {
    border-color: var(--accent-border);
    box-shadow: var(--shadow-3);
  }
  /* The glass itself: a layer behind the card's content. */
  .composer-card::before {
    content: "";
    position: absolute;
    inset: 0;
    z-index: -1;
    border-radius: inherit;
    background: var(--glass-surface);
    -webkit-backdrop-filter: var(--glass-blur);
    backdrop-filter: var(--glass-blur);
    pointer-events: none;
  }
  /* Solid where glass cannot be drawn or is not wanted. */
  @supports not ((backdrop-filter: blur(1px)) or (-webkit-backdrop-filter: blur(1px))) {
    .composer-card::before { background: var(--surface); }
  }
  @media (prefers-reduced-transparency: reduce) {
    .composer-card::before { background: var(--surface); -webkit-backdrop-filter: none; backdrop-filter: none; }
  }
  .composer-card.context-warn,
  .composer-card.context-warn:focus-within { border-color: var(--warn-border); animation: warn-pulse 1.6s ease-out 1; }
  @keyframes warn-pulse {
    0% { box-shadow: 0 0 0 0 var(--warn-border); }
    100% { box-shadow: 0 0 0 6px transparent; }
  }
  .context-warning { margin: 0; color: var(--warn); font-size: var(--text-xs); }
  .drop-zone {
    position: absolute;
    inset: var(--space-1);
    z-index: 3;
    display: grid;
    place-items: center;
    padding: var(--space-3);
    border: 2px dashed var(--accent-border);
    border-radius: var(--r-lg);
    background: var(--surface);
    color: var(--text-1);
    font-size: var(--text-sm);
    text-align: center;
    pointer-events: none;
  }
  .composer-card.drop-active { min-height: 9rem; }
  @media (prefers-reduced-motion: reduce) {
    .composer-card { transition: none; }
    .composer-card.context-warn { animation: none; }
  }
  /* While a turn runs the card itself says so: a slow light travels its top
     edge, so "is it working?" reads from the composer without the transcript. */
  .composer-card.running {
    border-color: var(--accent-border);
  }
  .composer-card.running::after {
    content: "";
    position: absolute;
    top: -1px;
    left: var(--space-4);
    right: var(--space-4);
    height: 2px;
    border-radius: 2px;
    background: linear-gradient(90deg, transparent 0%, var(--accent) 50%, transparent 100%);
    background-size: 40% 100%;
    background-repeat: no-repeat;
    animation: running-sweep 1.8s ease-in-out infinite;
    pointer-events: none;
  }
  @keyframes running-sweep {
    from { background-position: -40% 0; }
    to { background-position: 140% 0; }
  }
  /* The reference backdrop must lay text out exactly as the textarea does. */
  .composer-upper {
    position: relative;
  }
  .prompt-backdrop {
    position: absolute;
    inset: 0;
    z-index: 0;
    overflow: hidden;
    padding: 0;
    margin: 0;
    border: none;
    color: transparent;
    font: inherit;
    font-size: var(--text-md);
    line-height: inherit;
    white-space: pre-wrap;
    overflow-wrap: break-word;
    word-break: normal;
    scrollbar-gutter: stable;
    pointer-events: none;
  }
  .prompt-backdrop :global(mark.ref) {
    color: transparent;
    border-radius: 4px;
    background: var(--accent-soft);
    box-shadow: 0 0 0 1px var(--accent-border);
  }
  /* A finished reference reads as a chip: a fuller pill whose padding is a
     shadow spread, so the text above it never moves. */
  .prompt-backdrop :global(mark.ref-chip) {
    border-radius: 999px;
    background: var(--accent-soft);
    box-shadow:
      0 0 0 3px var(--accent-soft),
      0 0 0 4px var(--accent-border);
  }
  .prompt-backdrop :global(mark.ref-code),
  .prompt-backdrop :global(mark.ref-fence) {
    background: var(--sunken);
    box-shadow: none;
  }
  .prompt-backdrop :global(mark.ref-fence) {
    border-radius: 0;
  }
  .prompt-backdrop :global(mark.ref-link) {
    background: none;
    box-shadow: inset 0 -1px 0 var(--accent-border);
    border-radius: 0;
  }
  /* The ghost is the one part of the backdrop that is meant to be read. */
  .prompt-backdrop :global(.ghost) {
    color: var(--text-3);
  }
  /* At the five-line cap the top edge fades, so it reads as "more above". */
  .composer-upper.capped .prompt-input,
  .composer-upper.capped .prompt-backdrop {
    -webkit-mask-image: linear-gradient(to bottom, transparent 0, black 0.9rem);
    mask-image: linear-gradient(to bottom, transparent 0, black 0.9rem);
  }
  @media (prefers-reduced-motion: reduce) {
    .composer-card.running::after { animation: none; background-size: 100% 100%; opacity: 0.5; }
    .prompt-input { transition: none !important; }
  }
  /* Upper area: the prompt, and nothing else — the per-turn controls sit below,
     where every composer keeps the model chip. */
  .composer-upper {
    display: flex;
    align-items: flex-start;
    gap: 0.5rem;
  }
  .prompt-input {
    flex: 1;
    min-width: 0;
    width: 100%;
    border: none;
    outline: none;
    resize: none;
    overflow-y: auto;
    background: transparent;
    color: var(--text-1);
    font: inherit;
    font-size: var(--text-md);
    min-height: 2.6rem;
    position: relative;
    z-index: 1;
    padding: 0;
    margin: 0;
    white-space: pre-wrap;
    overflow-wrap: break-word;
    scrollbar-gutter: stable;
    /* The box grows and shrinks with the draft instead of snapping. */
    transition: height 120ms ease-out;
  }
  .prompt-input:focus-visible { outline: none; box-shadow: none; }
  .prompt-input::placeholder {
    color: var(--text-3);
  }
  .composer-bar {
    display: flex;
    align-items: center;
    gap: 0.5rem 0.75rem;
    padding-top: 0.25rem;
    flex-wrap: wrap;
  }
  /* Nothing to show until the turn has steps, or a Stop to report: the row
     then takes no room. */
  .turn-bar:not(:has(:global(button), :global(.control-note))) { padding: 0; }
  .bar-left {
    display: flex;
    align-items: center;
    gap: 0.3rem;
    flex: 1 1 0;
    min-width: 11rem;
  }
  /* One row on every page: the context line and then the model name give way,
     ending in an ellipsis, rather than the send action wrapping under a long
     project name. If even that is not enough, the right group takes a second
     row; controls never draw over each other. `nowrap` is for the triggers
     only: a pop-up inside the bar inherited it and ran off its own panel. */
  .bar-left > :global(*) { flex-shrink: 0; }
  .bar-left > :global(.context-line) { flex-shrink: 4; min-width: 2.5rem; }
  .bar-left > :global(.model-picker) { flex-shrink: 1; min-width: var(--control); }
  .bar-left > :global(* > button) { white-space: nowrap; }
  /* Per-turn settings sit on the right of the bar, ending in the send action. */
  .bar-right {
    margin-left: auto;
    display: flex;
    align-items: center;
    gap: 0.3rem;
    flex-wrap: wrap;
    min-width: 0;
    justify-content: flex-end;
  }
  /* A narrow bar keeps its controls on one line, except to give a dictation
     message the line under them. */
  .bar-right:has(> :global(.voice-error), > :global(.voice-notice)) { flex-wrap: wrap; }
  .shortcut-hint {
    color: var(--text-3);
    font-size: var(--text-xs);
    line-height: 1.35;
    margin: 0;
    text-align: right;
  }
  .composer-foot {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: var(--space-1) var(--space-3);
  }
  .composer-foot:empty { display: none; }
  .composer-foot > .shortcut-hint { margin-left: auto; }
  /* The hint's content comes from the view's snippet, so it carries the view's
     scope and not this component's — these have to be global to reach it. */
  :global(.shortcut-hint code) {
    padding: 0 0.22rem;
    border: 1px solid var(--border);
    border-radius: var(--r-sm);
    font-family: var(--font-mono);
    font-size: var(--text-2xs);
  }
  :global(.shortcut-hint .hint-link) {
    border: 0;
    padding: 0;
    background: transparent;
    color: var(--accent);
    font: inherit;
    cursor: pointer;
    text-decoration: underline;
  }

  /* One size for every control, on every page. */
  .composer-card { --control: 2.5rem; }
  :global(.composer-card .composer-bar :is(.action-trigger, .mode-trigger, .profile > .chip, .model-trigger, .voice-button, .schedule-toggle)) {
    min-height: var(--control);
    height: var(--control);
    box-sizing: border-box;
  }
  :global(.composer-card .composer-bar :is(.action-trigger, .voice-button)) { width: var(--control); }

  /* 2026-12-30 — every primary action is a circle with its icon, on every page
     and at every width. Its word and its key are the name and the tooltip. */
  :global(.composer-card .send) { width: var(--control); height: var(--control); min-width: var(--control); padding: 0; border-radius: 50%; }
  :global(.composer-card .send-label) { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; }
  :global(.composer-card .send .send-key) { display: none; }

  /* 2026-12-30 — compact follows the composer's own width, not the window's: a
     side panel or the terminal narrows the composer while the window stays
     wide, and the window rule left the model name under the microphone.
     The labels go and the icons stay; every control keeps its accessible name. */
  @container composer (max-width: 44.99rem) {
    .composer-card {
      --control: 2.75rem;
      gap: 0.3rem;
      padding: 0.55rem 0.6rem;
      border-radius: 1rem;
      box-shadow: none;
    }
    .prompt-input { min-height: 2.25rem; }
    .composer-bar { gap: 0.25rem; padding-top: 0.4rem; }
    .bar-left, .bar-right { gap: 0.2rem; }
    .shortcut-hint { display: none; }
    /* Visually hidden, never `display: none`: the label is the button's
       accessible name (2026-10-03 live round: Build's Run was nameless). */
    :global(.composer-card .composer-bar :is(.model-trigger, .mode-trigger, .profile > .chip, .schedule-toggle)) {
      width: var(--control);
      min-width: var(--control);
      padding: 0;
      justify-content: center;
    }
    /* The provider logo is a span too, and it is the control: it stays. */
    :global(.composer-card .composer-bar :is(.model-trigger, .mode-trigger, .profile > .chip, .schedule-toggle) > span:not(.provider-logo)),
    :global(.composer-card .composer-bar :is(.model-trigger, .mode-trigger, .profile > .chip, .schedule-toggle) > svg:last-child) { display: none; }
  }
  /* The wrappers only name their part; they add no box of their own. */
  .composer-above, .composer-below { display: contents; }

  /* ── At rest ──
     One line in the box, one line of small text under it. The same controls
     move, so nothing is drawn twice and each keeps its name and its menu. */
  .resting .composer-card {
    --control: 2.25rem;
    --rest-line: 1.75rem;
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto;
    align-items: center;
    gap: 0;
    padding: 0.375rem 0.5rem 0;
    border-color: transparent;
    border-radius: var(--r-xl);
    box-shadow: none;
    cursor: text;
  }
  /* The box is drawn around the first line only; the small text is under it. */
  .resting .composer-card::before {
    inset: 0 0 var(--rest-line);
    border: 1px solid var(--composer-edge);
    box-shadow: var(--shadow-1);
    transition: border-color 120ms ease;
  }
  .resting .composer-card:hover::before { border-color: var(--border-strong); }
  .resting .composer-card:focus-within::before { border-color: var(--accent-border); }
  /* Setup and problems still show at rest; the model's test badge does not. */
  .resting .composer-above { display: block; grid-area: 1 / 1 / auto / -1; min-width: 0; }
  .resting .composer-above > :global(*) { margin-bottom: 0.375rem; }
  .resting .composer-above > :global(.evidence) { display: none; }
  .resting .composer-below { display: none; }
  /* Only a Stop to report, or a problem with one, takes a row of its own. */
  .resting .composer-bar.turn-bar { display: block; grid-area: 2 / 1 / auto / -1; min-width: 0; }
  .resting .turn-bar:has(:global(.control-note)) { padding: 0.25rem 0.375rem 0.375rem; }
  .resting .composer-upper { grid-area: 3 / 1; padding-left: 2.75rem; align-items: center; min-height: 2.25rem; }
  .resting .prompt-input {
    height: 1.5rem !important;
    min-height: 0;
    line-height: 1.5rem;
    overflow: hidden;
    scrollbar-gutter: auto;
    transition: none;
  }
  .resting .prompt-input::placeholder { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .resting .composer-bar { display: contents; }
  .resting .bar-right { grid-area: 3 / 2; flex-wrap: nowrap; }
  .resting:not(.working) .bar-right > :global(.send) { display: none; }
  /* Touch asks every button for 44px of height, which made this circle an oval
     and the line taller. The circle keeps its size; the finger's area is 44px. */
  .resting .bar-right > :global(.send) { position: relative; min-height: 0 !important; }
  .resting .bar-right > :global(.send)::after { content: ""; position: absolute; inset: -0.3rem; }
  /* The small text: where it goes on the left; model, then mode, on the right. */
  .resting .bar-left,
  .resting .composer-foot { grid-area: 4 / 1 / auto / -1; height: var(--rest-line); margin-top: 0.375rem; align-items: center; }
  .resting .bar-left { --control: 1.5rem; justify-self: end; justify-content: flex-end; min-width: 0; max-width: 65%; gap: 0; }
  .resting .composer-foot { justify-self: start; max-width: 35%; padding-left: 0.375rem; flex-wrap: nowrap; overflow: hidden; white-space: nowrap; }
  .resting .composer-foot > :global(:not(:first-child)),
  .resting .bar-left > :global(.context-line),
  .resting .bar-left > :global(.action-menu:has(.is-tools)) { display: none; }
  .resting .bar-left > :global(*) { order: 2; }
  .resting .bar-left > :global(.model-picker) { order: 1; }
  /* `+` is in the box: placed against the card, one step above the small text. */
  .resting .bar-left > :global(.action-menu:not(:has(.is-tools))) {
    --control: 2.25rem;
    position: absolute;
    left: 0.5rem;
    bottom: calc(var(--rest-line) + 0.375rem);
  }
  :global(.composer.resting .composer-card .bar-left :is(.model-trigger, .mode-trigger, .profile > .chip, .schedule-toggle)) {
    width: auto;
    min-width: 0;
    padding: 0 0.375rem;
    gap: 0.35rem;
    font-size: var(--text-xs);
    font-weight: 400;
    color: var(--text-2);
  }
  :global(.composer.resting .composer-card .bar-left :is(.model-trigger, .mode-trigger, .profile > .chip, .schedule-toggle) > :is(svg, .icon, .provider-logo)) { display: none; }
  :global(.composer.resting .composer-card .bar-left :is(.model-trigger, .mode-trigger, .profile > .chip, .schedule-toggle) > span:not(.provider-logo)) { display: inline; }
  /* A phone on its side has one line and no small text (`app.css`), so the box
     is the whole card. */
  :global(:root[data-tight]) .resting .composer-card { --rest-line: 0px; }
  @media (max-height: 480px) and (pointer: coarse) {
    .resting.working:not(:focus-within) .composer-card { --rest-line: 0px; }
  }
  @container composer (max-width: 30rem) {
    .resting .composer-foot { display: none; }
    .resting .bar-left { max-width: 100%; }
    :global(.composer-card .composer-bar .action-trigger.is-tools) { width: var(--control); padding: 0; }
    :global(.composer-card .composer-bar .action-trigger .trigger-label) { display: none; }
    /* Room for its icon, not for a word cut to one letter; its panel says the rest. */
    .bar-left > :global(.context-line .summary-text) { display: none; }
    /* While Raiker works, Pause and Stop join the bar. What cannot be changed
       until it finishes steps aside, or the last two would share one place. */
    .working:not(.resting) .bar-left > :global(.action-menu:has(> button:disabled)) { display: none; }
  }
</style>
