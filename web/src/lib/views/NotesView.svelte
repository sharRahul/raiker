<script lang="ts">
  import { explain } from "../explain";
  import { showToast } from "../toast.svelte";
  /**
   * Raiker Notes — a linked-Markdown notebook, Obsidian's way of working
   * inside Raiker.
   *
   * The folder is the owner's (an Obsidian vault opens as is): notes, folders,
   * `[[links]]`, `#tags`, properties, backlinks, unlinked mentions, a local
   * graph, daily notes and search operators all behave as Obsidian's do. What
   * Raiker adds: saving never overwrites a change made elsewhere, an unlinked
   * mention becomes a link in one click, renaming rewrites every link, Raiker's
   * memory is a folder of notes you can edit, and Chat can read your notes.
   */
  import { onMount, tick } from "svelte";
  import { dropNoteDraft, dropStaleNoteDraft, keepNoteDraft, keepStaleNoteDraft, readNoteDraft, readStaleNoteDraft, type NoteDraft } from "../notesDraft";

  import { api, ApiError } from "../api";
  import Markdown from "../components/Markdown.svelte";
  import { headingId } from "../markdown";
  import { failure } from "../errorCopy";
  import { guardUnload, registerLeaveGuard } from "../leaveGuard";
  import NotesGraph from "../components/NotesGraph.svelte";
  import NotesTable from "../components/NotesTable.svelte";
  import NotesCanvas from "../components/NotesCanvas.svelte";
  import { graphLabel, noteHref, noteToMarkdown, openLinkQuery, radialLayout, suggestNotes } from "../notes";

  type Index = Awaited<ReturnType<typeof api.notes.list>>;
  type Note = Awaited<ReturnType<typeof api.notes.read>>;
  type Backlinks = Awaited<ReturnType<typeof api.notes.backlinks>>;
  type Graph = Awaited<ReturnType<typeof api.notes.graph>>;
  type Hit = Awaited<ReturnType<typeof api.notes.search>>[number];

  let index = $state<Index | null>(null);
  let note = $state<Note | null>(null);
  let draft = $state("");
  /** Said once when a reload's unsaved text is (or cannot be) restored. */
  let restoreNotice = $state("");
  // A rename that left some backlinks on the old name: shown on the renamed
  // note with a retry, until it succeeds or another note is opened.
  let relinkPending = $state<{ from: string; to: string; referrers: string[] } | null>(null);
  let relinking = $state(false);
  // A rename or trash in flight: the editor is read-only until it settles, so
  // an edit typed meanwhile cannot be saved to the old path or left behind.
  let moving = $state(false);
  /** Unsaved edits made to an older version of the open note, awaiting a decision. */
  let staleDraft = $state<NoteDraft | null>(null);
  let staleCopied = $state(false);
  /** The note just moved to the trash, offered back until another note opens. */
  let lastTrashed = $state<{ path: string; trashed: string } | null>(null);
  let undoing = $state(false);
  let saved = $state("");
  let mode = $state<"edit" | "read">("read");
  let backlinks = $state<Backlinks | null>(null);
  let graph = $state<Graph | null>(null);
  let query = $state("");
  let hits = $state<Hit[] | null>(null);
  let searchState = $state<"idle" | "loading" | "error">("idle");
  let problem = $state<string | null>(null);
  let conflict = $state(false);
  let status = $state("");
  let creating = $state(false);
  let newName = $state("");
  let renaming = $state(false);
  let renameTo = $state("");
  let editor = $state<HTMLTextAreaElement | null>(null);
  let suggestions = $state<string[]>([]);
  let activeSuggestion = $state(0);
  const suggestionListId = "note-link-suggestions";
  let linkStart = $state(-1);
  let saveTimer: ReturnType<typeof setTimeout> | null = null;
  let noteRequest = 0;
  let contextRequest = 0;
  let searchRequest = 0;
  let noteVersion = 0;
  let disposed = false;
  let savePending: Promise<boolean> | null = null;
  let saving = $state(false);
  const currentRequest = (request: number) => !disposed && request === noteRequest;

  async function loadContext(path: string, version = noteVersion): Promise<void> {
    const request = ++contextRequest;
    const [linked, mapped] = await Promise.all([api.notes.backlinks(path), api.notes.graph(path, 1)]);
    if (disposed || request !== contextRequest || version !== noteVersion || path !== note?.path) return;
    backlinks = linked;
    graph = mapped;
  }

  const names = $derived(index ? index.notes.map((item) => item.path.replace(/\.md$/i, "")) : []);
  const folders = $derived.by(() => {
    const grouped = new Map<string, Index["notes"]>();
    for (const item of index?.notes ?? []) {
      const folder = item.path.includes("/") ? item.path.slice(0, item.path.lastIndexOf("/")) : "";
      grouped.set(folder, [...(grouped.get(folder) ?? []), item]);
    }
    return [...grouped].sort(([a], [b]) => (a === "" ? -1 : b === "" ? 1 : a.localeCompare(b)));
  });
  const dirty = $derived(note !== null && draft !== saved);
  // Keep unsaved text for this tab until it is saved (see notesDraft.ts).
  $effect(() => {
    if (!note) return;
    if (dirty) keepNoteDraft(note.path, { content: draft, mtime: note.mtime });
    else dropNoteDraft(note.path);
  });
  const layout = $derived(note && graph ? radialLayout(note.path, graph.nodes.map((node) => node.path)) : {});

  function params(): URLSearchParams {
    const hash = window.location.hash;
    return new URLSearchParams(hash.includes("?") ? hash.slice(hash.indexOf("?") + 1) : "");
  }

  async function loadIndex(): Promise<void> {
    try {
      const listed = await api.notes.list();
      if (!disposed) index = listed;
    } catch (error) {
      if (disposed) return;
      problem = failure("Notes could not be read", "Nothing was changed.", "Check the notes folder in Memory › Controls, then reload.", error);
    }
  }

  async function open(path: string): Promise<void> {
    const request = ++noteRequest;
    if (!(await flushDraft())) {
      if (currentRequest(request) && note) window.history.replaceState(window.history.state, "", noteHref(note.path));
      return;
    }
    if (!currentRequest(request)) return;
    problem = null; conflict = false; renaming = false;
    try {
      const resolved = path.toLowerCase().endsWith(".md") ? path : (await api.notes.resolve(path, note?.path ?? "")).path;
      if (!currentRequest(request)) return;
      if (!resolved) {
        // Following a link to a note that does not exist creates it, as in Obsidian.
        await create(path);
        return;
      }
      const opened = await api.notes.read(resolved);
      if (!currentRequest(request)) return;
      const changedDuringRead = dirty || savePending !== null;
      if (changedDuringRead && !(await flushDraft())) {
        if (currentRequest(request) && note) window.history.replaceState(window.history.state, "", noteHref(note.path));
        return;
      }
      // A board edited while the note loaded saves before the note replaces
      // Canvas on screen; one that cannot save keeps Canvas (and its error) here.
      if (flushBoard && !(await flushBoard())) {
        if (currentRequest(request)) window.history.replaceState(window.history.state, "", "#/notes");
        return;
      }
      if (!currentRequest(request)) return;
      note = changedDuringRead && note?.path === opened.path ? note : opened;
      noteVersion += 1;
      draft = saved = note.content;
      backlinks = null; graph = null; suggestions = []; status = ""; restoreNotice = ""; lastTrashed = null; staleCopied = false;
      const kept = readNoteDraft(note.path);
      if (kept && kept.content !== note.content) {
        if (kept.mtime === note.mtime) {
          draft = kept.content;
          restoreNotice = "Restored edits that were not saved before the page reloaded.";
        } else {
          // Made against an older saved version: the newer note stays as it
          // is, and the edits are kept aside until the owner decides.
          keepStaleNoteDraft(note.path, kept);
          dropNoteDraft(note.path);
        }
      } else if (kept) dropNoteDraft(note.path);
      staleDraft = readStaleNoteDraft(note.path);
      if (staleDraft !== null && staleDraft.content === note.content) {
        dropStaleNoteDraft(note.path);
        staleDraft = null;
      }
      await loadContext(note.path);
      if (!currentRequest(request)) return;
      const heading = params().get("heading");
      if (heading) { await tick(); scrollToHeading(heading); }
    } catch (error) {
      if (!currentRequest(request)) return;
      problem = failure("The note could not be opened", "Nothing was changed.", "Pick it again from the list.", error);
    }
  }

  async function save(force = false): Promise<boolean> {
    while (savePending) {
      if (!(await savePending)) return false;
    }
    if (!note || (!dirty && !force)) return true;
    if (saveTimer) clearTimeout(saveTimer);
    const pending = saveSnapshot();
    savePending = pending;
    saving = true;
    try { return await pending; }
    finally { if (savePending === pending) { savePending = null; saving = false; } }
  }

  /** The open board's flush while Canvas is on screen (null otherwise). */
  let flushBoard: (() => Promise<boolean>) | null = null;

  async function flushDraft(): Promise<boolean> {
    while (dirty || savePending) {
      if (!(await save())) return false;
    }
    // A board edit that cannot be saved keeps Canvas (and the edit) on screen.
    if (flushBoard && !(await flushBoard())) return false;
    return true;
  }

  async function saveSnapshot(): Promise<boolean> {
    if (!note) return true;
    const selected = note;
    const version = noteVersion;
    const submitted = draft;
    const current = () => !disposed && version === noteVersion && note?.path === selected.path;
    try {
      const next = await api.notes.save(selected.path, submitted, selected.mtime);
      if (!current()) return false;
      note = next; saved = next.content; conflict = false; status = draft === submitted ? "Saved" : "";
      void loadContext(next.path, version).catch(() => {});
      void loadIndex();
      return true;
    } catch (error) {
      if (!current()) return false;
      if (error instanceof ApiError && error.reasonCode === "note_changed_elsewhere") {
        conflict = true;
        status = "";
      } else {
        problem = failure("The note was not saved", "Your text is still here.", "Try saving again.", error);
      }
      return false;
    }
  }

  async function keepMine(): Promise<void> {
    if (!note) return;
    const request = ++noteRequest;
    const path = note.path;
    try {
      const fresh = await api.notes.read(path);
      if (!currentRequest(request) || note?.path !== path) return;
      note = { ...note, mtime: fresh.mtime };
      await save(true);
    } catch (error) {
      if (currentRequest(request)) problem = failure("The note could not be checked", "Your text is still here.", "Try again.", error);
    }
  }

  /** Put the older edits into the editor; saving them replaces the newer text. */
  function useStaleDraft(): void {
    if (!note || staleDraft === null) return;
    draft = staleDraft.content;
    dropStaleNoteDraft(note.path);
    staleDraft = null;
  }

  async function copyStaleDraft(): Promise<void> {
    if (staleDraft === null) return;
    try {
      await navigator.clipboard.writeText(staleDraft.content);
      staleCopied = true;
    } catch {
      staleCopied = false;
    }
  }

  function discardStaleDraft(): void {
    if (!note) return;
    dropStaleNoteDraft(note.path);
    staleDraft = null;
  }

  async function reloadTheirs(): Promise<void> {
    if (!note) return;
    const request = ++noteRequest;
    const path = note.path;
    const previousDraft = draft;
    try {
      const fresh = await api.notes.read(path);
      if (!currentRequest(request) || note?.path !== path || draft !== previousDraft) return;
      note = fresh;
      noteVersion += 1;
      draft = saved = fresh.content; conflict = false;
      await loadContext(path);
    } catch (error) {
      if (currentRequest(request)) problem = failure("The newer note could not be opened", "Your text is still here.", "Try again.", error);
    }
  }

  function edited(event?: Event): void {
    status = "";
    if (saveTimer) clearTimeout(saveTimer);
    saveTimer = setTimeout(() => void save(), 900);
    const composing = event instanceof InputEvent && event.isComposing;
    const open = editor && !composing ? openLinkQuery(draft, editor.selectionStart) : null;
    linkStart = open?.start ?? -1;
    suggestions = open ? suggestNotes(names, open.query) : [];
    activeSuggestion = 0;
  }

  async function pick(name: string): Promise<void> {
    const field = editor;
    if (!field || linkStart < 0) return;
    const caret = field.selectionStart;
    if (openLinkQuery(draft, caret)?.start !== linkStart) return;
    const after = draft.slice(caret);
    const closing = after.startsWith("]]") ? "" : "]]";
    const short = name.includes("/") && names.filter((n) => n.split("/").pop() === name.split("/").pop()).length === 1 ? name.split("/").pop()! : name;
    draft = draft.slice(0, linkStart) + short + closing + after;
    suggestions = []; linkStart = -1;
    const position = draft.length - after.length + (closing ? 0 : 2);
    const path = note?.path;
    await tick();
    if (editor !== field || note?.path !== path) return;
    field.focus();
    field.setSelectionRange(position, position);
    edited();
  }

  function keydown(event: KeyboardEvent): void {
    if (event.isComposing || event.keyCode === 229) return;
    if ((event.ctrlKey || event.metaKey) && event.key === "s") {
      event.preventDefault();
      void save();
    } else if (event.key === "Escape" && suggestions.length > 0) {
      event.preventDefault();
      suggestions = [];
    } else if ((event.key === "ArrowDown" || event.key === "ArrowUp") && suggestions.length > 0) {
      event.preventDefault();
      const direction = event.key === "ArrowDown" ? 1 : -1;
      activeSuggestion = (activeSuggestion + direction + suggestions.length) % suggestions.length;
    } else if (event.key === "Enter" && suggestions.length > 0) {
      event.preventDefault();
      void pick(suggestions[activeSuggestion]);
    } else if (["ArrowLeft", "ArrowRight", "Home", "End", "Tab"].includes(event.key)) {
      suggestions = [];
    }
  }

  /** Put the note in the address bar without the hashchange that would open it a second time. */
  function showNote(path: string): void {
    const href = noteHref(path);
    if (window.location.hash !== href) window.history.pushState(window.history.state, "", href);
  }

  async function create(name: string): Promise<void> {
    const request = ++noteRequest;
    if (!(await flushDraft())) return;
    if (!currentRequest(request)) return;
    const path = name.trim();
    if (!path) return;
    try {
      const made = await api.notes.create(path, `# ${path.split("/").pop()}\n\n`);
      if (!currentRequest(request)) return;
      creating = false; newName = "";
      // Open it here rather than waiting on a hashchange, which does not fire
      // when the address already names this note. The sidebar refreshes on its
      // own: a slow index walk must not hold the new note's editor closed.
      showNote(made.path);
      void loadIndex();
      await open(made.path);
      mode = "edit";
    } catch (error) {
      if (!currentRequest(request)) return;
      problem = failure("The note was not created", "Nothing was changed.", "Use a name without # | ^ : [ ], or open the note that already has it.", error);
    }
  }

  async function today(): Promise<void> {
    const request = ++noteRequest;
    if (!(await flushDraft())) return;
    if (!currentRequest(request)) return;
    try {
      const daily = await api.notes.daily();
      await loadIndex();
      if (!currentRequest(request)) return;
      showNote(daily.path);
      await open(daily.path);
    } catch (error) {
      if (!currentRequest(request)) return;
      problem = failure("Today's note could not be opened", "Nothing was changed.", "Try again.", error);
    }
  }

  async function rename(): Promise<void> {
    if (!note || !renameTo.trim() || moving) return;
    moving = true;
    try { await renameNow(); } finally { moving = false; }
  }

  async function renameNow(): Promise<void> {
    if (!note) return;
    const request = ++noteRequest;
    const selected = note;
    const name = renameTo.trim();
    if (!(await flushDraft())) return;
    if (!currentRequest(request)) return;
    const folder = selected.path.includes("/") ? selected.path.slice(0, selected.path.lastIndexOf("/") + 1) : "";
    const target = name.includes("/") ? name : folder + name;
    try {
      const moved = await api.notes.rename(selected.path, target);
      if (!currentRequest(request)) return;
      renaming = false;
      status = moved.links_updated ? `Renamed; ${moved.links_updated} note${moved.links_updated === 1 ? "" : "s"} relinked` : "Renamed";
      relinkPending = moved.links_failed?.length ? { from: selected.path, to: moved.path, referrers: moved.links_failed } : null;
      await loadIndex();
      if (!currentRequest(request)) return;
      window.location.hash = noteHref(moved.path);
    } catch (error) {
      if (!currentRequest(request)) return;
      problem = failure("The note was not renamed", "Nothing was changed.", "Pick a name no other note in that folder has.", error);
    }
  }

  async function retryRelink(): Promise<void> {
    const pending = relinkPending;
    if (!pending || relinking) return;
    relinking = true;
    try {
      const done = await api.notes.relink(pending.from, pending.to, pending.referrers);
      const left = done.links_failed ?? [];
      relinkPending = left.length ? { ...pending, referrers: left } : null;
      if (done.links_updated) status = `${done.links_updated} note${done.links_updated === 1 ? "" : "s"} relinked`;
    } catch (error) {
      problem = failure("The links were not updated", "The renamed note is unchanged.", "Try again.", error);
    } finally {
      relinking = false;
    }
  }

  async function trash(): Promise<void> {
    if (!note || moving) return;
    moving = true;
    try { await trashNow(); } finally { moving = false; }
  }

  async function trashNow(): Promise<void> {
    if (!note) return;
    const request = ++noteRequest;
    const path = note.path;
    if (!(await flushDraft())) return;
    if (!currentRequest(request)) return;
    try {
      const where = await api.notes.trash(path);
      if (!currentRequest(request)) return;
      status = `Moved to ${where.trashed}`;
      lastTrashed = { path, trashed: where.trashed };
      note = null; backlinks = null; graph = null;
      noteVersion += 1;
      contextRequest += 1;
      await loadIndex();
    } catch (error) {
      if (!currentRequest(request)) return;
      problem = failure("The note was not moved to the trash", "Nothing was changed.", "Try again.", error);
    }
  }

  async function undoTrash(): Promise<void> {
    const item = lastTrashed;
    if (!item || undoing) return;
    undoing = true;
    problem = null;
    try {
      const restored = await api.notes.restore(item.trashed, item.path);
      lastTrashed = null;
      await loadIndex();
      showToast(`Put back “${restored.path}”`);
      // Trash left this note's address in place, so setting it again fires no
      // hashchange: open it here.
      showNote(restored.path);
      await open(restored.path);
    } catch (error) {
      problem = failure("The note was not put back", "It is still in the vault's .trash folder.", "A note with that name may exist now; rename it and try again.", error);
    } finally {
      undoing = false;
    }
  }

  async function linkMention(source: string, line: number): Promise<void> {
    if (!note) return;
    const version = noteVersion;
    const path = note.path;
    try {
      await api.notes.linkMention(source, line, path);
      if (disposed || version !== noteVersion) return;
      await loadContext(path, version);
    } catch (error) {
      if (disposed || version !== noteVersion) return;
      problem = failure("The mention was not linked", "Nothing was changed.", "Open that note and link it there.", error);
    }
  }

  async function search(): Promise<void> {
    const text = query.trim();
    const request = ++searchRequest;
    hits = null;
    searchState = text ? "loading" : "idle";
    if (!text) return;
    const current = () => !disposed && request === searchRequest && query.trim() === text;
    try {
      const found = await api.notes.search(text);
      if (!current()) return;
      hits = found;
      searchState = "idle";
    } catch {
      if (current()) searchState = "error";
    }
  }

  async function route(): Promise<void> {
    if (disposed || !/^#\/?notes(?:[?/]|$)/.test(window.location.hash)) return;
    const p = params();
    const wanted = p.get("note");
    const searched = p.get("search");
    if (searched !== null) {
      query = searched;
      await search();
    }
    if (wanted && wanted !== note?.path) await open(wanted);
    else if (wanted && note) {
      // A link to a heading in the note already open: no reload, just the jump.
      const heading = p.get("heading");
      if (heading) { await tick(); scrollToHeading(heading); }
    }
  }

  function scrollToHeading(heading: string): void {
    document.getElementById(headingId(heading))?.scrollIntoView();
  }

  onMount(() => {
    const stopGuard = registerLeaveGuard(flushDraft);
    const stopUnload = guardUnload(() => dirty || saving);
    void loadIndex().then(route);
    const onHash = () => void route();
    window.addEventListener("hashchange", onHash);
    return () => {
      disposed = true;
      stopGuard();
      stopUnload();
      noteRequest += 1;
      contextRequest += 1;
      searchRequest += 1;
      window.removeEventListener("hashchange", onHash);
      if (saveTimer) clearTimeout(saveTimer);
    };
  });
</script>

<div class="notes">
  <aside class="files" aria-label="Notes">
    <form class="search" role="search" onsubmit={(event) => { event.preventDefault(); void search(); }}>
      <input type="search" aria-label="Search notes" placeholder="Search — tag:, path:, [status:draft]" bind:value={query} oninput={() => { searchRequest += 1; hits = null; searchState = "idle"; }} />
    </form>
    <div class="file-actions">
      <button type="button" class="btn btn-soft btn-sm" onclick={() => (creating = !creating)}>New note</button>
      <button type="button" class="btn btn-ghost btn-sm" onclick={() => void today()}>Today</button>
    </div>
    {#if creating}
      <form class="new-note" onsubmit={(event) => { event.preventDefault(); void create(newName); }}>
        <!-- svelte-ignore a11y_autofocus -->
        <input type="text" aria-label="New note name" placeholder="Folder/Note name" bind:value={newName} autofocus />
      </form>
    {/if}
    {#if searchState === "loading"}
      <p role="status">Searching notes…</p>
    {:else if searchState === "error"}
      <p role="alert">Note search is unavailable.</p>
      <button type="button" class="btn btn-soft btn-sm" onclick={() => void search()}>Retry search</button>
    {:else if hits !== null}
      <p class="count" role="status">{hits.length === 0 ? "No matching notes" : `${hits.length} result${hits.length === 1 ? "" : "s"}`}</p>
      <ul>
        {#each hits as hit (hit.path)}
          <li><a href={noteHref(hit.path)} class:active={note?.path === hit.path}><b>{hit.name}</b><small>{hit.snippet}</small></a></li>
        {/each}
      </ul>
    {:else if index}
      {#each folders as [folder, items] (folder)}
        {#if folder}<p class="folder">{folder}</p>{/if}
        <ul>
          {#each items as item (item.path)}
            <li><a href={noteHref(item.path)} class:active={note?.path === item.path}>{item.name}</a></li>
          {/each}
        </ul>
      {/each}
      {#if index.notes.length === 0}<p class="empty">No notes yet. Make one, or open today's.</p>{/if}
      {#if index.tags.length}
        <p class="folder">Tags</p>
        <div class="tags">
          {#each index.tags.slice(0, 30) as tag (tag.tag)}
            <a href={`#/notes?search=${encodeURIComponent(`tag:${tag.tag}`)}`}>#{tag.tag} <small>{tag.count}</small></a>
          {/each}
        </div>
      {/if}
      <p class="root" title={index.root}>{index.root}</p>
    {/if}
  </aside>

  <section class="page" aria-label="Note content" aria-busy={saving}>
    {#if problem}<p class="notice notice-danger" role="alert">{problem}</p>{/if}
    {#if lastTrashed && !note}
      <p class="trashed-note" role="status">
        Moved “{lastTrashed.path}” to the trash.
        <button type="button" class="btn btn-soft btn-sm" disabled={undoing} onclick={() => void undoTrash()}>{undoing ? "Putting back…" : "Undo"}</button>
      </p>
    {/if}
    {#if note}
      <header class="note-head">
        {#if renaming}
          <form onsubmit={(event) => { event.preventDefault(); void rename(); }}>
            <!-- svelte-ignore a11y_autofocus -->
            <input type="text" aria-label="New name" bind:value={renameTo} autofocus />
            <button type="submit" class="btn btn-soft btn-sm" disabled={moving}>Rename</button>
            <button type="button" class="btn btn-ghost btn-sm" onclick={() => (renaming = false)}>Cancel</button>
          </form>
        {:else}
          <h2 class="note-name"><button type="button" class="title" title="Rename" onclick={() => { renaming = true; renameTo = note?.name ?? ""; }}>{note.name}</button></h2>
        {/if}
        <div class="head-actions">
          <span class="status" role="status">{saving ? "Saving…" : dirty ? "Unsaved changes" : status}</span>
          <button type="button" class="btn btn-soft btn-sm" disabled={saving || !dirty} onclick={() => void save()}>Save note</button>
          <div class="segmented" role="group" aria-label="View">
            <button type="button" class:on={mode === "read"} aria-pressed={mode === "read"} onclick={() => { void save(); mode = "read"; }}>Read</button>
            <button type="button" class:on={mode === "edit"} aria-pressed={mode === "edit"} onclick={() => (mode = "edit")}>Edit</button>
          </div>
          <button type="button" class="btn btn-ghost btn-sm" disabled={moving} onclick={() => void trash()}>Move to trash</button>
        </div>
      </header>
      <p class="path">{note.path}</p>
      {#if restoreNotice}<p class="restore-note" role="status">{restoreNotice}</p>{/if}
      {#if relinkPending && relinkPending.to === note.path}
        <p class="restore-note" role="status" data-testid="relink-pending">
          {relinkPending.referrers.length} note{relinkPending.referrers.length === 1 ? "" : "s"} still link{relinkPending.referrers.length === 1 ? "s" : ""} to the old name: {relinkPending.referrers.join(", ")}.
          <button type="button" class="btn btn-soft btn-sm" disabled={relinking} onclick={() => void retryRelink()}>{relinking ? "Updating…" : "Update links"}</button>
        </p>
      {/if}
      {#if staleDraft !== null}
        <div class="notice" role="status" data-testid="stale-draft">
          You have unsaved edits from before a reload, made to an older version of this note. The newer saved
          version is shown and has not been changed.
          <details>
            <summary>Show my older edits</summary>
            <pre class="stale-text">{staleDraft.content}</pre>
          </details>
          <button type="button" class="btn btn-soft btn-sm" onclick={useStaleDraft}>Use my edits</button>
          <button type="button" class="btn btn-ghost btn-sm" onclick={() => void copyStaleDraft()}>{staleCopied ? "Copied" : "Copy my edits"}</button>
          <button type="button" class="btn btn-ghost btn-sm" onclick={discardStaleDraft}>Discard them</button>
        </div>
      {/if}
      {#if conflict}
        <div class="notice" role="alert">
          This note changed somewhere else (Obsidian, another tool or a sync) since you opened it.
          <button type="button" class="btn btn-soft btn-sm" onclick={() => void reloadTheirs()}>Use the newer version</button>
          <button type="button" class="btn btn-ghost btn-sm" onclick={() => void keepMine()}>Keep mine</button>
        </div>
      {/if}
      {#if Object.keys(note.properties).length}
        <dl class="properties" aria-label="Properties">
          {#each Object.entries(note.properties) as [key, value] (key)}
            <dt>{key}</dt><dd>{Array.isArray(value) ? value.join(", ") : String(value ?? "")}</dd>
          {/each}
        </dl>
      {/if}
      {#if mode === "edit"}
        <div class="editor">
          <textarea
            bind:this={editor}
            bind:value={draft}
            readonly={moving}
            aria-label="Note text"
            aria-autocomplete="list"
            aria-controls={suggestions.length ? suggestionListId : undefined}
            aria-activedescendant={suggestions.length ? `${suggestionListId}-${activeSuggestion}` : undefined}
            spellcheck="true"
            oninput={edited}
            oncompositionend={edited}
            onclick={() => (suggestions = [])}
            onkeydown={keydown}
            onblur={() => void save()}
          ></textarea>
          {#if suggestions.length}
            <ul class="suggest" id={suggestionListId} role="listbox" aria-label="Link to note">
              {#each suggestions as name, index (name)}
                <li id={`${suggestionListId}-${index}`} role="option" aria-selected={index === activeSuggestion}><button type="button" tabindex="-1" onmousedown={(event) => event.preventDefault()} onclick={() => void pick(name)}>{name}</button></li>
              {/each}
            </ul>
          {/if}
        </div>
      {:else}
        <article class="reading"><Markdown text={noteToMarkdown(draft)} inAppLinks /></article>
      {/if}
    {:else if index}
      <div class="welcome">
        <h2>Your notes</h2>
        <p use:explain>Write in Markdown and link ideas with <code>[[Note name]]</code>. Tag with <code>#tag</code>. Links work both ways, so every note shows what links to it.</p>
        <p use:explain>Choose a <a href="#/memory?tab=controls">Notes folder in Memory Controls</a> under Advanced memory management to share this notebook with Raiker's linked memory. Ask in Chat about something you wrote, and Raiker can read your notes to answer.</p>
      </div>
      {#if index.notes.length > 0}<NotesGraph /><NotesTable />{/if}
      <NotesCanvas notes={index.notes} onflush={(flush) => { flushBoard = flush; }} />
    {/if}
  </section>

  {#if note}
    <aside class="context" aria-label="About this note">
      {#if note.headings.length}
        <section><h2>Outline</h2>
          <ul>{#each note.headings as heading (heading.line)}<li style={`padding-left:${(heading.level - 1) * 0.75}rem`}><a href={noteHref(note.path, heading.text)}>{heading.text}</a></li>{/each}</ul>
        </section>
      {/if}
      {#if backlinks}
        <section><h2>Linked mentions <small>{backlinks.linked.length}</small></h2>
          {#if backlinks.linked.length === 0}<p class="empty">No note links here yet.</p>{/if}
          <ul>{#each backlinks.linked as item (`${item.path}:${item.line}`)}<li><a href={noteHref(item.path)}><b>{item.name}</b><small>{item.context}</small></a></li>{/each}</ul>
        </section>
        {#if backlinks.unlinked.length}
          <section><h2>Unlinked mentions <small>{backlinks.unlinked.length}</small></h2>
            <ul>
              {#each backlinks.unlinked as item (`${item.path}:${item.line}`)}
                <li class="mention">
                  <a href={noteHref(item.path)}><b>{item.name}</b><small>{item.context}</small></a>
                  <button type="button" class="btn btn-soft btn-sm" onclick={() => void linkMention(item.path, item.line)}>Link</button>
                </li>
              {/each}
            </ul>
          </section>
        {/if}
      {/if}
      {#if graph && graph.nodes.length > 1}
        <section><h2>Local graph</h2>
          <svg viewBox="0 0 260 260" role="img" aria-label={`${note.name} and the ${graph.nodes.length - 1} notes it connects to`}>
            {#each graph.edges as edge (`${edge.source}>${edge.target}`)}
              {#if layout[edge.source] && layout[edge.target]}
                <line x1={layout[edge.source].x} y1={layout[edge.source].y} x2={layout[edge.target].x} y2={layout[edge.target].y} />
              {/if}
            {/each}
            {#each graph.nodes as node (node.path)}
              {#if layout[node.path]}
                <a href={noteHref(node.path)}>
                  <circle cx={layout[node.path].x} cy={layout[node.path].y} r={node.path === note.path ? 7 : 4 + Math.min(node.links_in, 4)} class:centre={node.path === note.path} />
                  <text x={layout[node.path].x} y={layout[node.path].y + 18} text-anchor="middle">{graphLabel(node.name)}<title>{node.name}</title></text>
                </a>
              {/if}
            {/each}
          </svg>
        </section>
      {/if}
      {#if note.links.some((link) => !link.resolved)}
        <section><h2>Not yet written</h2>
          <ul>{#each [...new Set(note.links.filter((link) => !link.resolved).map((link) => link.target))] as target (target)}<li><a href={noteHref(target)}>{target}</a></li>{/each}</ul>
        </section>
      {/if}
    </aside>
  {/if}
</div>

<style>
  .stale-text { max-height: 12rem; overflow: auto; white-space: pre-wrap; font-size: var(--text-sm); margin: var(--space-2) 0; }
  .notes { display:grid; grid-template-columns:minmax(12rem,16rem) minmax(0,1fr) minmax(14rem,18rem); gap:var(--space-4); min-height:70vh; }
  .files, .context { border-right:1px solid var(--border); padding-right:var(--space-3); overflow:auto; }
  .context { border-right:none; border-left:1px solid var(--border); padding:0 0 0 var(--space-3); }
  .files ul, .context ul { list-style:none; margin:0 0 var(--space-3); padding:0; }
  .files a, .context a { display:block; padding:var(--space-1) var(--space-2); border-radius:var(--r-sm); color:var(--text-1); text-decoration:none; overflow-wrap:anywhere; }
  .files a:hover, .files a.active, .context a:hover { background:var(--raised); }
  .files a.active { font-weight:500; }
  small { display:block; color:var(--text-2); font-size:var(--text-xs); overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
  .tags a small { display:inline; }
  .search input, .new-note input { width:100%; box-sizing:border-box; }
  .file-actions { display:flex; gap:var(--space-2); margin:var(--space-2) 0; }
  .folder { margin:var(--space-3) 0 var(--space-1); color:var(--text-2); font-size:var(--text-xs); text-transform:uppercase; letter-spacing:.04em; }
  .tags { display:flex; flex-wrap:wrap; gap:var(--space-1); }
  .tags a { display:inline-block; font-size:var(--text-sm); }
  .root { color:var(--text-2); font-size:var(--text-xs); overflow-wrap:anywhere; margin-top:var(--space-4); }
  .count, .empty, .path { color:var(--text-2); font-size:var(--text-sm); }
  .page { min-width:0; }
  .note-head { display:flex; align-items:center; justify-content:space-between; gap:var(--space-3); flex-wrap:wrap; }
  .note-head h2 { margin:0; font-size:var(--text-xl); }
  .title { all:unset; cursor:text; }
  .title:focus-visible { outline:2px solid var(--focus-ring); outline-offset:2px; }
  .head-actions { display:flex; align-items:center; gap:var(--space-2); flex-wrap:wrap; min-width:0; }
  .head-actions > button { white-space:nowrap; flex:none; }
  .trashed-note { display:flex; align-items:center; gap:var(--space-2); flex-wrap:wrap; color:var(--text-2); font-size:var(--text-sm); }
  .restore-note { color:var(--text-2); font-size:var(--text-sm); margin:0 0 var(--space-2); }
  .status { color:var(--text-2); font-size:var(--text-sm); min-width:5rem; text-align:right; }
  .segmented { display:inline-flex; flex:none; border:1px solid var(--border); border-radius:var(--r-md); overflow:hidden; }
  .segmented button { all:unset; padding:var(--space-1) var(--space-3); cursor:pointer; font-size:var(--text-sm); }
  .segmented button.on { background:var(--raised); font-weight:500; }
  .properties { display:grid; grid-template-columns:max-content 1fr; gap:var(--space-1) var(--space-3); margin:var(--space-3) 0; padding:var(--space-2) var(--space-3); border:1px solid var(--border); border-radius:var(--r-md); font-size:var(--text-sm); }
  .properties dt { color:var(--text-2); }
  .properties dd { margin:0; overflow-wrap:anywhere; }
  .editor { position:relative; }
  textarea { width:100%; min-height:60vh; box-sizing:border-box; font-family:var(--font-mono, ui-monospace, monospace); font-size:var(--text-sm); line-height:1.6; resize:vertical; }
  .suggest { position:absolute; left:var(--space-3); top:var(--space-3); z-index:2; margin:0; padding:var(--space-1); list-style:none; background:var(--surface); border:1px solid var(--border); border-radius:var(--r-md); box-shadow:var(--shadow-2); max-width:20rem; }
  .suggest button { all:unset; display:block; width:100%; box-sizing:border-box; padding:var(--space-1) var(--space-2); cursor:pointer; border-radius:var(--r-sm); }
  .suggest button:hover, .suggest [aria-selected="true"] button { background:var(--raised); }
  .reading { max-width:46rem; line-height:1.7; }
  .context h2 { font-size:var(--text-sm); margin:var(--space-3) 0 var(--space-1); }
  .context h2 small { display:inline; }
  .mention { display:flex; align-items:center; gap:var(--space-1); }
  .mention a { flex:1; min-width:0; }
  svg { width:100%; height:auto; }
  svg line { stroke:var(--border-strong, var(--border)); stroke-width:1; }
  svg circle { fill:var(--text-2); }
  svg circle.centre { fill:var(--accent, var(--text-1)); }
  svg text { fill:var(--text-2); font-size:12px; }
  .welcome { max-width:40rem; }
  @media (max-width: 64rem) {
    .notes { grid-template-columns:minmax(0,1fr); }
    .files, .context { border:none; padding:0; }
    .context { order:3; }
  }
</style>
