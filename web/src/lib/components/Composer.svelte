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
    /** Let the surface above pass beneath the capsule's top edge. Only for a
     *  view whose scroller pads its end by `--composer-overlap`. */
    overlap?: boolean;
    /** A context guardrail sentence; the card turns amber while it is set. */
    contextWarning?: string | null;
    /** What a drop adds, said inside the dashed drop zone. */
    dropLabel?: string;
    /** Nothing written yet in an empty conversation: the card sits a little
     *  larger, as the one thing on the page to do. */
    empty?: boolean;
    /** Mark `/command` and `@mention` tokens behind the text as they are typed. */
    highlightReferences?: boolean;
    /** Where Enter sends what is written, shown only while there is a draft. */
    sendTarget?: string;
    /** Faint text after the draft that Tab (or → at the end) accepts. */
    suggestion?: string;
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
    overlap = false,
    contextWarning = null,
    dropLabel = "Drop documents, data files or images here to add them as context",
    empty = false,
    highlightReferences = true,
    suggestion = "",
    sendTarget = "",
  }: Props = $props();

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
    if (now !== lastTyped) draftUndo.record(lastSeen, now);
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

<form
  class="composer"
  class:overlap
  onsubmit={(event) => {
    event.preventDefault();
    onsubmit();
  }}
>
  <div
    class="composer-card {cardClass}"
    role="group"
    aria-label={ariaLabel}
    class:drop-active={dropActive}
    class:context-warn={contextWarning !== null}
    class:running={turnActive}
    class:empty
    {...dropHandlers}
  >
    {@render above?.()}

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

    {@render below?.()}

    {#if turnActive && turn}
      <!-- While a turn is running the composer's job changes: it is no longer
           where the next question is written, it is where this one is stopped
           or corrected. -->
      <div class="composer-bar">{@render turn()}</div>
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
    --composer-overlap: var(--space-6);
    position: relative;
    z-index: 2;
    padding-top: var(--space-3);
    /* The capsule floats: margin below and at the sides, never flush to the edge. */
    padding-bottom: var(--space-4);
    width: min(calc(100% - 2 * var(--space-4)), 47.5rem);
    margin-inline: auto;
    background: transparent;
  }
  /* The transcript passes beneath the capsule's top edge. */
  .composer.overlap { margin-top: calc(-1 * var(--composer-overlap)); padding-top: 0; }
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
  .composer-card.empty {
    padding: var(--space-5, 1.25rem);
  }
  .composer-card.empty .prompt-input {
    min-height: 3.6rem;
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
  .bar-left {
    display: flex;
    align-items: center;
    gap: 0.3rem;
    flex-wrap: wrap;
    min-width: 0;
  }
  /* 2026-11-15 — a bar that carries the context line keeps everything on one
     row: the left group shrinks and the context line (the only flexible item,
     ComposerContext) ends in an ellipsis, rather than the model picker or the
     send action wrapping to a second row under a long project name. */
  .bar-left:has(> :global(.context-line)) {
    flex: 1 1 0;
    flex-wrap: nowrap;
  }
  .bar-left:has(> :global(.context-line)) > :global(:not(.context-line)) {
    flex-shrink: 0;
    white-space: nowrap;
  }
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

  /* Keep the controls on a common baseline and touch target across surfaces. */
  :global(.composer-card .action-trigger),
  :global(.composer-card .mode-trigger),
  :global(.composer-card .profile .chip),
  :global(.composer-card .model-trigger),
  :global(.composer-card .voice-button) { min-height: 2.5rem; height: 2.5rem; box-sizing: border-box; }
  :global(.composer-card .action-trigger:not(.is-tools)),
  :global(.composer-card .voice-button) { width: 2.5rem; }

  :global(.design-composer .send), :global(.chat-composer .send), :global(.composer-build .send) { width: 2.5rem; height: 2.5rem; min-width: 2.5rem; padding: 0; border-radius: 50%; }
  :global(.design-composer .send-label), :global(.chat-composer .send-label), :global(.composer-build .send-label) { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; }
  /* 2026-12-13 — at rest on a wide screen, Send names itself and its key
     ("Send ↵"), so no separate "Enter sends" line is needed under the bar.
     Compact widths keep the circle (the media rules below hide the label). */
  :global(.composer-card .send.has-key) { width: auto; padding: 0 0.95rem; border-radius: var(--r-pill); gap: 0.35rem; }
  :global(.composer-card .send.has-key .send-label) { position: static; width: auto; height: auto; overflow: visible; clip: auto; }
  :global(.composer-card .send.has-key :is(svg, .icon)) { display: none; }

  /* Kept after the base rules so compact declarations win without changing a
     single desktop selector. */
  @media (max-width: 63.9rem) {
    .composer { flex-shrink: 0; padding-top: var(--space-2); }
    .composer-card {
      gap: .3rem;
      padding: .55rem .6rem;
      border-radius: 1rem;
      box-shadow: none;
    }
    .prompt-input { min-height: 2.25rem; resize: none; }
    /* Wraps rather than drops: a control that gates or steers a turn moves to a
       second row instead of leaving the screen. */
    .composer-bar { flex-wrap: wrap; gap: .25rem; padding-top: .4rem; }
    .bar-left, .bar-right { flex-wrap: nowrap; gap: .2rem; }
    .bar-right { margin-left: auto; width: auto; justify-content: flex-end; }
    .shortcut-hint { display: none; }
    :global(.composer-card .composer-scope),
    :global(.composer-card .context-control) { display: none; }
    :global(.design-composer .model-scope) { display: flex; }
    :global(.design-composer .model-scope select) { max-width: 8rem; }
    :global(.composer-card .send) {
      width: 2.75rem;
      height: 2.75rem;
      min-width: 2.75rem;
      margin-left: 0;
      padding: 0;
      border-radius: 50%;
    }
    /* Visually hidden, never `display: none`: the label is the button's
       accessible name, and hiding it that way left every composer's primary
       action nameless at phone width — found by the 2026-10-03 live round,
       where Build's Run could not be found by its name at 390 px. */
    :global(.composer-card .send.has-key) { width: 2.5rem; padding: 0; border-radius: 50%; }
    :global(.composer-card .send.has-key :is(svg, .icon)) { display: inline-block; }
    :global(.composer-card .send.has-key .send-label) { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); }
    :global(.composer-card .send .send-key) { display: none; }
    :global(.composer-card .send-label) {
      position: absolute;
      width: 1px;
      height: 1px;
      margin: -1px;
      padding: 0;
      overflow: hidden;
      clip: rect(0 0 0 0);
      white-space: nowrap;
      border: 0;
    }
    :global(.composer-card .model-trigger) {
      min-width: 2.75rem;
      width: 2.75rem;
      height: 2.75rem;
      padding: 0;
      justify-content: center;
    }
    /* `> span` hid the provider logo along with the label, because the logo is
       a span and not an svg — so below 1024px the model control was an empty
       circle and no window narrower than a laptop said which model would
       answer. The label and the effort chip go; the logo is the control. */
    :global(.composer-card .model-trigger > span:not(.provider-logo)),
    :global(.composer-card .model-trigger > svg:last-child),
    :global(.composer-card .approval-trigger > span),
    :global(.composer-card .approval-trigger > svg:last-child) { display: none; }
    :global(.composer-card .approval-trigger) {
      width: 2.75rem;
      height: 2.75rem;
      padding: 0;
      justify-content: center;
    }
  }
</style>
