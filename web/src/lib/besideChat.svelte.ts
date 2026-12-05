/**
 * Pin beside — Raiker's answer to a reference agent's session tiles.
 *
 * the reference agent tiles any number of sessions anywhere in a pane tree. Raiker keeps one
 * conversation primary and allows exactly one more beside it: enough to watch
 * one piece of work while doing another, without a layout to manage. The pinned
 * conversation is a full Chat — its own composer, its own running turn — next
 * to Chat or Build. On a narrow window the two share the space as tabs.
 *
 * Only the session id is kept, in session storage, so a reload keeps the pane
 * and nothing about the conversation leaves the governed API.
 */
const KEY = "raiker.beside.session";

function read(): string | null {
  try {
    return sessionStorage.getItem(KEY);
  } catch {
    return null;
  }
}

export const besideChat = $state<{ sessionId: string | null; focused: "main" | "beside" }>({
  sessionId: typeof sessionStorage === "undefined" ? null : read(),
  focused: "main",
});

function keep(sessionId: string | null): void {
  try {
    if (sessionId === null) sessionStorage.removeItem(KEY);
    else sessionStorage.setItem(KEY, sessionId);
  } catch {
    // Without storage the pane still works; it just does not survive a reload.
  }
}

export function openBeside(sessionId: string): void {
  besideChat.sessionId = sessionId;
  besideChat.focused = "beside";
  keep(sessionId);
}

export function closeBeside(): void {
  besideChat.sessionId = null;
  besideChat.focused = "main";
  keep(null);
}

/** Tests only. */
export function resetBeside(): void {
  closeBeside();
}
