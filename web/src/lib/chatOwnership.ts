/**
 * Per-conversation turn ownership, after a reference agent's desktop
 * (`store/session-states.ts`): every conversation owns its own running turn,
 * and the view only shows one of them.
 *
 * Chat used to own one stream at a time, so opening another conversation while
 * a turn ran had to wait for it. A running turn's stream is the HTTP response
 * the turn runs in, so it cannot simply be dropped; instead Chat *parks* the
 * conversation here — its turn objects, still being written by their stream —
 * and opens the other one. Opening the parked conversation again takes the
 * live turns back, so the answer is still arriving where it was left.
 *
 * As the reference agent's design rule puts it, a background turn finishing may update
 * badges, but it must never replace the foreground transcript or move focus:
 * while one runs, Recent chats keeps saying Running; when it ends, that label
 * settles and a toast names it.
 */
import { recordRecentTurnStatus } from "./recentTurnStatus.svelte";
import { showToast } from "./toast.svelte";

export interface ParkedConversation<T> {
  turns: T[];
  nextId: number;
  title: string;
}

const parked = new Map<string, ParkedConversation<unknown>>();

/** Keep a conversation's live turns while another conversation is open. */
export function parkConversation<T>(sessionId: string, conversation: ParkedConversation<T>): void {
  parked.set(sessionId, conversation as ParkedConversation<unknown>);
}

/** Take a parked conversation back into view; null when it is not parked. */
export function takeParkedConversation<T>(sessionId: string): ParkedConversation<T> | null {
  const conversation = parked.get(sessionId);
  if (conversation === undefined) return null;
  parked.delete(sessionId);
  return conversation as ParkedConversation<T>;
}

/**
 * A parked conversation's turn ended. Once nothing in it is still streaming,
 * it is released (opening it reads the stored transcript, which now holds the
 * answer) and the owner is told, without the view moving.
 */
export function settleParked<T extends Parameters<typeof recordRecentTurnStatus>[1][number]>(sessionId: string, outcome: "completed" | "failed" | "needs_approval"): void {
  const conversation = parked.get(sessionId) as ParkedConversation<T> | undefined;
  if (conversation === undefined || conversation.turns.some((turn) => turn.streaming)) return;
  parked.delete(sessionId);
  recordRecentTurnStatus(sessionId, conversation.turns);
  const title = conversation.title || "A chat";
  if (outcome === "failed") showToast(`“${title}” stopped with an error. Open it to see what happened.`, "error");
  else if (outcome === "needs_approval") showToast(`“${title}” is waiting for your approval.`);
  else showToast(`“${title}” finished.`);
  window.dispatchEvent(new Event("raiker:chats-changed"));
}

/** Tests only. */
export function resetChatOwnership(): void {
  parked.clear();
}
