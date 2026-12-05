/**
 * Unsaved Notes edits kept for this browser tab, so a reload or forced reload
 * does not lose text typed since the last save.
 *
 * Session storage on purpose: it lives with the tab and is cleared with it.
 * Note text is never written to local storage, which would leave a plaintext
 * copy outside the encrypted workspace. A crash that loses the tab loses this
 * copy too; that needs a server-side draft.
 */
const PREFIX = "raiker.notes.draft:";
const STALE = "raiker.notes.stale-draft:";

/**
 * Drafts are keyed by instance as well as note path: two Raiker instances
 * served from one origin (`/instances/<name>`) can each have a note with the
 * same path, and one must never restore into the other.
 */
function key(prefix: string, path: string): string {
  const scope = typeof location === "undefined" ? "" : location.pathname;
  return `${prefix}${scope}::${path}`;
}

export interface NoteDraft {
  content: string;
  /** The saved version the edits were made against. */
  mtime: number;
}

function store(): Storage | null {
  try {
    return typeof sessionStorage === "undefined" ? null : sessionStorage;
  } catch {
    return null;
  }
}

export function keepNoteDraft(path: string, draft: NoteDraft): void {
  try { store()?.setItem(key(PREFIX, path), JSON.stringify(draft)); } catch { /* full or blocked: the leave guard still applies */ }
}

export function readNoteDraft(path: string): NoteDraft | null {
  try {
    const raw = store()?.getItem(key(PREFIX, path));
    if (!raw) return null;
    const value = JSON.parse(raw) as Partial<NoteDraft>;
    return typeof value.content === "string" && typeof value.mtime === "number" ? { content: value.content, mtime: value.mtime } : null;
  } catch {
    return null;
  }
}

export function dropNoteDraft(path: string): void {
  try { store()?.removeItem(key(PREFIX, path)); } catch { /* nothing kept */ }
}

/**
 * Edits made against an older saved version (review 05 §7). They are not put
 * into the editor — the newer saved note stays as it is — but they are kept,
 * under a key of their own, until the owner uses, copies or discards them.
 */
export function keepStaleNoteDraft(path: string, draft: NoteDraft): void {
  try { store()?.setItem(key(STALE, path), JSON.stringify(draft)); } catch { /* full or blocked */ }
}

export function readStaleNoteDraft(path: string): NoteDraft | null {
  try {
    const raw = store()?.getItem(key(STALE, path));
    if (!raw) return null;
    const value = JSON.parse(raw) as Partial<NoteDraft>;
    return typeof value.content === "string" && typeof value.mtime === "number" ? { content: value.content, mtime: value.mtime } : null;
  } catch {
    return null;
  }
}

export function dropStaleNoteDraft(path: string): void {
  try { store()?.removeItem(key(STALE, path)); } catch { /* nothing kept */ }
}
