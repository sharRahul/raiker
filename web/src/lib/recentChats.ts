import { HELLO_CHAT_TITLE } from "./setupConversation";
/**
 * QUI-C06 — the conversations the sidebar lists: pinned ones, then recent ones.
 *
 * The owner's own chats only: a routine's thread is work Raiker advances on its
 * own and lives in Work › Chats. Untitled, archived and Incognito conversations
 * are left out, because this list stays on screen whatever page is open.
 */
import type { WorkThread } from "./apiTypes";

export interface RecentChat {
  readonly sessionId: string;
  readonly title: string;
  readonly href: string;
  readonly pinned: boolean;
  /** The host is running a turn in it, whichever window started that turn. */
  readonly running: boolean;
}

export const RECENT_CHAT_LIMIT = 5;
export const PINNED_CHAT_LIMIT = 5;
/** Both groups together, so pinning more never makes the sidebar longer than this. */
export const SIDEBAR_CHAT_LIMIT = 7;

/** Where a conversation is continued: Build work in Build, the rest in Chat. */
export function conversationHref(sessionId: string, origin: string | undefined): string {
  return `#/${origin === "build" ? "build" : "new-chat"}?session=${encodeURIComponent(sessionId)}`;
}

export function sidebarChats(threads: readonly WorkThread[]): { pinned: RecentChat[]; recent: RecentChat[] } {
  const chats = threads
    .filter((thread) => thread.kind === "chat" && !thread.archived && !thread.incognito && thread.title.trim() !== "" && thread.title !== HELLO_CHAT_TITLE)
    .sort((a, b) => Date.parse(b.updated_at) - Date.parse(a.updated_at))
    .map((thread) => ({
      sessionId: thread.session_id,
      title: thread.title,
      href: conversationHref(thread.session_id, thread.origin),
      pinned: thread.pinned === true,
      running: (thread.live_turn ?? null) !== null,
    }));
  const pinned = chats.filter((chat) => chat.pinned).slice(0, PINNED_CHAT_LIMIT);
  const room = Math.min(RECENT_CHAT_LIMIT, SIDEBAR_CHAT_LIMIT - pinned.length);
  return { pinned, recent: chats.filter((chat) => !chat.pinned).slice(0, room) };
}
