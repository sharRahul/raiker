/**
 * QUI-H01 — Home's composer hands its message to Chat.
 *
 * Chat listens for `raiker:compose` while it is mounted, but it mounts only on
 * its first visit. An event dispatched before that fires into an empty room, so
 * the message also waits here as a one-shot request Chat takes when it mounts
 * (the same pattern `scheduleHandoff.ts` uses for Tasks). Whichever side takes
 * it first sends it; the other finds nothing. Home never sends a prompt itself:
 * there is one governed send path, Chat's `submit()`.
 */
import type { ComposerAttachment } from "./composerAttachments.svelte";
import type { ConversationProfile } from "./conversationProfile";

/** A message for Chat, with any files already uploaded on Home. */
export interface ChatHandoff {
  text: string;
  attachments: ComposerAttachment[];
  /** QUI-W05 — the name the new conversation is kept under in Threads. */
  title?: string;
  /** QUI-P02 — the profile chosen on Home's composer, for the new conversation. */
  profile?: ConversationProfile;
  /** The model picked on Home; both empty means the default was picked. */
  model?: { profileId: string; model: string };
  /** The default Home was showing, when the message follows it. */
  shown?: { profile_id: string; model: string };
  /** How the words were entered, when dictation was part of it. */
  voice?: { dictated: boolean; typedBefore: boolean; editedAfter: boolean };
}

let pending: ChatHandoff | null = null;

/**
 * Cancelled sends kept for Home. They live in this tab's session storage so a
 * reload does not lose them; session, not local, storage so the text never
 * outlives the tab on disk. A thumbnail's object URL dies with the page, so it
 * is not kept: the attachment itself is already uploaded and stays referenced.
 */
const HOME_DRAFTS_KEY = "raiker.home.drafts";
let memoryDrafts: ChatHandoff[] = [];

function readDrafts(): ChatHandoff[] {
  try {
    const raw = sessionStorage.getItem(HOME_DRAFTS_KEY);
    const parsed: unknown = raw ? JSON.parse(raw) : [];
    return Array.isArray(parsed) ? parsed.filter((item): item is ChatHandoff =>
      typeof item === "object" && item !== null && typeof (item as ChatHandoff).text === "string"
      && Array.isArray((item as ChatHandoff).attachments)) : [];
  } catch {
    return memoryDrafts;
  }
}

function writeDrafts(drafts: ChatHandoff[]): void {
  memoryDrafts = drafts;
  try {
    if (drafts.length) sessionStorage.setItem(HOME_DRAFTS_KEY, JSON.stringify(drafts));
    else sessionStorage.removeItem(HOME_DRAFTS_KEY);
  } catch { /* storage unavailable: kept in memory for this page */ }
}

/** A cancelled waiting send remains editable on Home. */
export function keepHandoffOnHome(handoff: ChatHandoff): void {
  const kept: ChatHandoff = {
    ...handoff,
    attachments: handoff.attachments.map((attachment) => {
      const rest = { ...attachment };
      delete rest.previewUrl;
      return rest;
    }),
  };
  writeDrafts([...readDrafts(), kept]);
}

export function takeHomeDraft(): ChatHandoff | null {
  const [first, ...rest] = readDrafts();
  writeDrafts(rest);
  return first ?? null;
}

export function homeDraftCount(): number {
  return readDrafts().length;
}

export const COMPOSE_EVENT = "raiker:compose";

/**
 * Give `text` to Chat: to the mounted Chat now, or to the next one that mounts.
 * Attachments are already uploaded and governed; only their references cross.
 */
export function handOffToChat(
  text: string,
  attachments: ComposerAttachment[] = [],
  title?: string,
  profile?: ConversationProfile,
  chosen: Pick<ChatHandoff, "model" | "shown" | "voice"> = {},
): boolean {
  const message = text.trim();
  if (message === "") return false;
  const previous = pending;
  const handed: ChatHandoff = {
    text: message,
    attachments: [...attachments],
    ...(title ? { title } : {}),
    ...(profile && profile !== "standard" ? { profile } : {}),
    ...chosen,
  };
  pending = handed;
  const accepted = window.dispatchEvent(
    new CustomEvent(COMPOSE_EVENT, { cancelable: true, detail: { text: message, sessionId: null, fromHandoff: true } }),
  );
  if (!accepted && pending === handed) pending = previous;
  return accepted;
}

/** Take the waiting message, if any. Reading it clears it. */
export function takeChatHandoff(): ChatHandoff | null {
  const message = pending;
  pending = null;
  return message;
}
