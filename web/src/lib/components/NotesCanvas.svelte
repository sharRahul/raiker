<script lang="ts">
  /**
   * Notes follow-up — Canvas boards.
   *
   * A board is a JSON Canvas file (`.canvas`) in the notebook, the open format
   * Obsidian uses, so it opens in either. Cards are text or links to notes;
   * drag a card (or select it and use the arrow keys) to move it, and connect
   * two cards. Layout saves itself shortly after each change against the
   * version that was read: a board changed elsewhere is never overwritten.
   * Fields another editor wrote are kept as they are.
   */
  import { onDestroy } from "svelte";
  import { api, ApiError } from "../api";
  import { failure } from "../errorCopy";
  import { guardUnload } from "../leaveGuard";
  import {
    CANVAS_GRID, addNoteCard, addTextCard, asCanvasDoc, canvasFrame, connectNodes,
    editText, moveNode, noteHref, removeNode, safeCanvasUrl, type CanvasDoc, type CanvasNode,
  } from "../notes";

  let { notes = [], onflush }: {
    notes?: { path: string; name: string }[];
    /** Hands the parent this board's flush, so leaving waits for (and is refused by) a failed save. */
    onflush?: (flush: (() => Promise<boolean>) | null) => void;
  } = $props();

  type Entry = { path: string; name: string; mtime: number };
  let boards = $state<Entry[]>([]);
  /** 2026-12-14 sweep — "No boards yet" showed while the list was still being read. */
  let listedOnce = $state(false);
  let current = $state<string>("");
  let doc = $state<CanvasDoc>({ nodes: [], edges: [] });
  let mtime = $state<number | null>(null);
  let selected = $state<string | null>(null);
  let connectFrom = $state<string | null>(null);
  let newName = $state("");
  let noteToAdd = $state("");
  let problem = $state<string | null>(null);
  let conflict = $state(false);
  let status = $state<"" | "Saving…" | "Saved" | "Unsaved changes">("");
  let timer: ReturnType<typeof setTimeout> | null = null;
  let loadToken = 0;
  let dirty = $state(false);
  let switching = $state(false);
  let saving: Promise<void> | null = null;

  async function loadList(open?: string) {
    problem = null;
    try {
      const listed = await api.notes.canvases();
      boards = Array.isArray(listed?.canvases) ? (listed.canvases as Entry[]) : [];
      const target = open ?? (boards.some((b) => b.path === current) ? current : boards[0]?.path ?? "");
      if (target) await openBoard(target);
      else { current = ""; doc = { nodes: [], edges: [] }; mtime = null; }
      listedOnce = true;
    } catch (error) {
      problem = failure("Boards could not be listed", "Your notes are unchanged.", "Choose Retry to try again.", error);
    }
  }
  void loadList();
  $effect(() => {
    onflush?.(() => flush());
  });
  const stopUnload = guardUnload(() => dirty || saving !== null);
  onDestroy(() => {
    onflush?.(null);
    stopUnload();
    loadToken += 1;
    if (dirty || saving !== null) void flush();
  });

  async function openBoard(path: string, discard = false) {
    const token = ++loadToken;
    switching = true;
    try {
      if (!discard && !await flush()) return;
      if (token !== loadToken) return;
      const board = await api.notes.canvas(path);
      if (token !== loadToken) return;
      current = board.path;
      doc = asCanvasDoc(board.document);
      mtime = board.mtime;
      selected = null;
      connectFrom = null;
      conflict = false;
      dirty = false;
      problem = null;
      status = "";
    } catch (error) {
      if (token === loadToken) problem = failure("This board could not be opened", "Nothing was changed.", "Choose another board or Retry.", error);
    } finally {
      if (token === loadToken) switching = false;
    }
  }

  async function createBoard() {
    const name = newName.trim();
    if (!name || switching || !await flush()) return;
    problem = null;
    try {
      const board = await api.notes.saveCanvas(name, { nodes: [], edges: [] }, null);
      newName = "";
      await loadList(board.path);
    } catch (error) {
      problem = failure("The board could not be created", "A board with that name may already exist.", "Choose another name.", error);
    }
  }

  async function trashBoard() {
    if (!current || switching) return;
    switching = true;
    try {
      if (!await flush()) return;
      await api.notes.trashCanvas(current);
      current = "";
      await loadList();
    } catch (error) {
      problem = failure("The board could not be moved to trash", "It is unchanged.", "Choose Retry.", error);
    } finally {
      switching = false;
    }
  }

  function change(next: CanvasDoc) {
    if (switching) return;
    doc = next;
    dirty = true;
    status = "Unsaved changes";
    if (timer) clearTimeout(timer);
    timer = setTimeout(() => void flush(), 600);
  }

  async function save() {
    const path = current;
    dirty = false;
    status = "Saving…";
    try {
      const saved = await api.notes.saveCanvas(path, doc as unknown as Record<string, unknown>, mtime);
      mtime = saved.mtime;
      problem = null;
      status = dirty ? "Unsaved changes" : "Saved";
    } catch (error) {
      dirty = true;
      if (error instanceof ApiError && error.reasonCode === "note_changed_elsewhere") {
        conflict = true;
        status = "Unsaved changes";
      } else {
        problem = failure("The board could not be saved", "Your last changes are still on screen.", "Choose Retry.", error);
        status = "Unsaved changes";
      }
    }
  }

  async function flush(): Promise<boolean> {
    if (timer !== null) {
      clearTimeout(timer);
      timer = null;
    }
    if (saving === null) {
      saving = drainSaves().finally(() => { saving = null; });
    }
    await saving;
    return !dirty;
  }

  async function drainSaves() {
    while (current && dirty && !conflict) {
      await save();
      if (problem) break;
    }
  }

  const frame = $derived(canvasFrame(doc));
  const byId = $derived(new Map(doc.nodes.map((n) => [n.id, n])));
  const held = $derived(selected === null ? null : byId.get(selected) ?? null);
  const centre = (n: CanvasNode) => ({ x: n.x - frame.left + n.width / 2, y: n.y - frame.top + n.height / 2 });

  function pick(id: string) {
    if (connectFrom && connectFrom !== id) {
      change(connectNodes(doc, connectFrom, id));
      connectFrom = null;
    }
    selected = id;
  }

  let drag: { id: string; dx: number; dy: number; startX: number; startY: number; moved: boolean } | null = null;
  /** Kept from the press: Safari's click does not say it came from a finger. */
  let touched = false;
  function down(event: PointerEvent, node: CanvasNode) {
    if ((event.target as HTMLElement).closest("textarea, a, button")) return;
    // A finger on a card may be panning the board, so a tap picks the card and
    // its handle moves it. A mouse picks and drags in one go.
    touched = event.pointerType === "touch";
    if (touched) return;
    pick(node.id);
    grab(event, node);
  }
  function grab(event: PointerEvent, node: CanvasNode) {
    drag = { id: node.id, dx: event.clientX - node.x, dy: event.clientY - node.y, startX: event.clientX, startY: event.clientY, moved: false };
    (event.currentTarget as HTMLElement).setPointerCapture?.(event.pointerId);
  }
  function move(event: PointerEvent) {
    if (!drag) return;
    if (Math.abs(event.clientX - drag.startX) + Math.abs(event.clientY - drag.startY) < 4 && !drag.moved) return;
    drag.moved = true;
    doc = moveNode(doc, drag.id, event.clientX - drag.dx, event.clientY - drag.dy);
  }
  function tap(event: MouseEvent, node: CanvasNode) {
    if (!touched || (event.target as HTMLElement).closest("textarea, a, button")) return;
    pick(node.id);
  }
  function up() {
    if (drag?.moved) change(doc);
    drag = null;
  }
  function key(event: KeyboardEvent, node: CanvasNode) {
    if ((event.target as HTMLElement).closest("textarea")) return;
    const step: Record<string, [number, number]> = {
      ArrowLeft: [-CANVAS_GRID, 0], ArrowRight: [CANVAS_GRID, 0], ArrowUp: [0, -CANVAS_GRID], ArrowDown: [0, CANVAS_GRID],
    };
    if (event.key in step) {
      event.preventDefault();
      const [dx, dy] = step[event.key];
      change(moveNode(doc, node.id, node.x + dx, node.y + dy));
    } else if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      pick(node.id);
    }
  }

  function addCard() {
    const [next, id] = addTextCard(doc);
    change(next);
    selected = id;
  }
  function addNote() {
    if (!noteToAdd) return;
    const [next, id] = addNoteCard(doc, noteToAdd);
    change(next);
    selected = id;
    noteToAdd = "";
  }
  function removeSelected() {
    if (!selected) return;
    change(removeNode(doc, selected));
    selected = null;
    connectFrom = null;
  }
  const label = (n: CanvasNode) =>
    n.type === "file" ? (n.file ?? "").replace(/\.md$/i, "").split("/").pop() || "Note"
    : n.type === "link" ? n.url ?? "Link"
    : n.type === "group" ? n.label ?? "Group"
    : (n.text ?? "").split("\n")[0].slice(0, 60) || "Empty card";
</script>

<section class="canvas-view" aria-labelledby="notes-canvas-h" data-testid="notes-canvas">
  <header>
    <h2 id="notes-canvas-h">Canvas</h2>
    {#if boards.length > 0}
      <select aria-label="Board" value={current} disabled={switching} onchange={(event) => {
        const select = event.currentTarget;
        const path = select.value;
        select.value = current;
        void openBoard(path);
      }}>
        {#each boards as board (board.path)}<option value={board.path}>{board.name}</option>{/each}
      </select>
    {/if}
    <form class="inline" onsubmit={(e) => { e.preventDefault(); void createBoard(); }}>
      <input bind:value={newName} placeholder="New board name" aria-label="New board name" />
      <button type="submit" disabled={!newName.trim()}>New board</button>
    </form>
    {#if status}<span class="muted" role="status">{status}</span>{/if}
  </header>

  {#if problem}
    <p class="problem" role="alert">{problem} <button type="button" onclick={() => void (dirty ? flush() : loadList())}>Retry</button></p>
  {/if}
  {#if conflict}
    <p class="problem" role="alert">
      This board changed elsewhere, so your last change was not saved.
      <button type="button" disabled={switching} onclick={() => void openBoard(current, true)}>Use the newer version</button>
    </p>
  {/if}

  {#if current}
    <div class="tools" role="toolbar" aria-label="Board tools">
      <button type="button" onclick={addCard}>Add card</button>
      {#if notes.length > 0}
        <select bind:value={noteToAdd} aria-label="Note to add">
          <option value="">Add a note…</option>
          {#each notes as note (note.path)}<option value={note.path}>{note.name}</option>{/each}
        </select>
        <button type="button" onclick={addNote} disabled={!noteToAdd}>Add note</button>
      {/if}
      <button type="button" disabled={!selected} aria-pressed={connectFrom !== null}
        onclick={() => (connectFrom = connectFrom ? null : selected)}>
        {connectFrom ? "Choose a card to connect…" : "Connect"}
      </button>
      <button type="button" disabled={!selected} onclick={removeSelected}>Remove card</button>
      <button type="button" class="quiet" onclick={() => void trashBoard()}>Move board to trash</button>
    </div>

    <div class="board" role="group" inert={switching} aria-label={`Board ${current}`}>
      <div class="plane" style:width={`${frame.width}px`} style:height={`${frame.height}px`}>
        <svg width={frame.width} height={frame.height} aria-hidden="true">
          {#each doc.edges as edge (edge.id)}
            {@const a = byId.get(edge.fromNode)}
            {@const b = byId.get(edge.toNode)}
            {#if a && b}
              <line x1={centre(a).x} y1={centre(a).y} x2={centre(b).x} y2={centre(b).y} />
            {/if}
          {/each}
        </svg>
        {#each doc.nodes as node (node.id)}
          <!-- 2026-12-14 sweep — a group, not a button: a card holds a link or
               its text box, and a control inside a button is unreachable to
               screen readers. Enter or Space still selects it, and the
               arrows move it, so it keeps its tab stop and key handler. -->
          <!-- svelte-ignore a11y_no_noninteractive_tabindex, a11y_no_noninteractive_element_interactions -->
          <div
            class="card" class:selected={selected === node.id} class:group={node.type === "group"}
            role="group" tabindex="0" aria-roledescription="card"
            aria-label={`${node.type === "file" ? "Note" : "Card"}: ${label(node)}${selected === node.id ? ", selected" : ""}`}
            style:left={`${node.x - frame.left}px`} style:top={`${node.y - frame.top}px`}
            style:width={`${node.width}px`} style:height={`${node.height}px`}
            onpointerdown={(e) => down(e, node)} onpointermove={move} onpointerup={up} onpointercancel={up}
            onclick={(e) => tap(e, node)} onkeydown={(e) => key(e, node)}
          >
            {#if node.type === "text"}
              {#if selected === node.id}
                <textarea aria-label="Card text" value={node.text ?? ""}
                  oninput={(e) => change(editText(doc, node.id, (e.currentTarget as HTMLTextAreaElement).value))}></textarea>
              {:else}
                <p>{node.text || "Empty card"}</p>
              {/if}
            {:else if node.type === "file"}
              <a href={noteHref(node.file ?? "")}>{label(node)}</a>
            {:else if node.type === "link"}
              {@const href = safeCanvasUrl(node.url)}
              {#if href}<a {href} rel="noopener noreferrer" target="_blank">{node.url}</a>{:else}<span>{node.url}</span>{/if}
            {:else}
              <span class="muted">{label(node)}</span>
            {/if}
          </div>
        {/each}
        {#if held}
          <button
            type="button" class="handle" aria-label={`Move ${label(held)}`}
            style:left={`${held.x - frame.left}px`} style:top={`${held.y - frame.top + held.height + 6}px`}
            onpointerdown={(e) => grab(e, held)} onpointermove={move} onpointerup={up} onpointercancel={up}
            onkeydown={(e) => key(e, held)}
          >Move</button>
        {/if}
      </div>
    </div>
    <p class="muted"><span class="by-mouse">Drag a card, or select it and use the arrow keys.</span><span class="by-touch">Tap a card, then drag Move below it.</span> Saved as <code>{current}</code>, which Obsidian also opens.</p>
  {:else if !problem && !listedOnce}
    <p class="muted" role="status">Reading boards…</p>
  {:else if !problem}
    <p class="muted">No boards yet. Name one to start; it is saved as a <code>.canvas</code> file in your notes.</p>
  {/if}
</section>

<style>
  .canvas-view { margin-top: var(--space-5); display: grid; gap: var(--space-3); }
  header, .tools, .inline { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-2); }
  header { gap: var(--space-3); }
  h2 { margin: 0; font-size: var(--text-lg); }
  select, input, button { min-height: 36px; padding: 0 0.6rem; border: 1px solid var(--border-strong); border-radius: var(--r-md); background: var(--surface); color: var(--text-1); font: inherit; font-size: var(--text-sm); }
  button { cursor: pointer; }
  button:disabled { opacity: 0.5; cursor: default; }
  button[aria-pressed="true"] { border-color: var(--accent); }
  .quiet { margin-left: auto; color: var(--text-2); }
  .board { overflow: auto; max-height: 60vh; border: 1px solid var(--border); border-radius: var(--r-md); background: var(--surface); }
  .plane { position: relative; }
  svg { position: absolute; inset: 0; pointer-events: none; }
  line { stroke: var(--text-2); stroke-width: 1.5; }
  .card { position: absolute; box-sizing: border-box; padding: var(--space-2); overflow: hidden; border: 1px solid var(--border-strong); border-radius: var(--r-md); background: var(--surface); cursor: grab; font-size: var(--text-sm); }
  .card.group { background: transparent; border-style: dashed; }
  .card.selected { z-index: 1; border-color: var(--accent); box-shadow: 0 0 0 2px var(--accent); }
  .card:focus-visible { outline: 3px solid var(--focus-ring); outline-offset: 2px; }
  .card p { margin: 0; white-space: pre-wrap; }
  textarea { width: 100%; height: 100%; box-sizing: border-box; border: 0; resize: none; background: transparent; color: var(--text-1); font: inherit; }
  .handle, .by-touch { display: none; }
  @media (pointer: coarse) {
    select, input, button { min-height: 2.75rem; }
    .handle { position: absolute; z-index: 2; display: inline-flex; align-items: center; gap: var(--space-1); touch-action: none; box-shadow: var(--shadow-1); }
    .by-mouse { display: none; }
    .by-touch { display: inline; }
  }
  @media (max-width: 40rem) {
    header > select, .inline { flex: 1 1 100%; }
    .inline input { flex: 1; min-width: 0; }
    .tools select { flex: 1 1 8rem; min-width: 0; }
    .quiet { margin-left: 0; }
    .board { max-height: 65dvh; }
  }
  .muted { color: var(--text-2); font-size: var(--text-sm); margin: 0; }
  .problem { color: var(--danger); font-size: var(--text-sm); margin: 0; }
  @media (prefers-reduced-motion: no-preference) { .card { transition: box-shadow 120ms; } }
</style>
