/**
 * Where a notice leads, and when the page being shown already says it.
 *
 * BUG-309. The dock showed *Approval needed* on Approvals, over the queue that
 * listed the same approval, because nothing knew which page a notice was about.
 * The approval card had learned not to cover its own queue (FIXED-621); the
 * notice about that approval had not. This is the rule for every destination,
 * not a patch for one: a notice whose subject is the page on screen is already
 * answered by that page.
 */
import type { Notification as RaikerNotification } from "./apiTypes";

/**
 * Raised on `window` whenever this page marks a notice read. The bell and the
 * dock each read notifications on their own; without this, marking one read in
 * either left the other counting it until its next poll — the bell still said
 * *1* on Approvals after the dock had read the approval notice.
 */
export const NOTICES_CHANGED = "raiker:notices-changed";

/** Tell every reader on this page that the notice record changed. */
export function announceNoticesChanged(): void {
  if (typeof window !== "undefined") window.dispatchEvent(new Event(NOTICES_CHANGED));
}

/** The record every notice is kept in, whatever its kind. */
export const NOTICE_RECORD = "#/observe?tab=notifications";

export function noticeReturnLink(hash: string): string | null {
  const query = new URLSearchParams(hash.split("?", 2)[1] ?? "");
  const from = query.get("fromNotice");
  if (!from) return null;
  return `${NOTICE_RECORD}&notice=${encodeURIComponent(from)}${query.get("noticeFilter") === "unread" ? "&filter=unread" : ""}`;
}

export function noticeJourney(notice: RaikerNotification, unreadOnly = false): string {
  const destination = noticeDestination(notice);
  if (destination.startsWith(NOTICE_RECORD)) return destination;
  return `${destination}${destination.includes("?") ? "&" : "?"}fromNotice=${encodeURIComponent(notice.notification_id)}${unreadOnly ? "&noticeFilter=unread" : ""}`;
}

/** Kinds with a page of their own. Everything else lands on the record. */
const DESTINATIONS: Record<string, string> = {
  approval_pending: "#/approvals",
  critical_approval_pending: "#/approvals",
  // QUI-F05 — a question is answered where it was asked, or on Approvals.
  question_pending: "#/approvals",
  task_finished: "#/tasks",
  task_failed: "#/tasks",
  // BUG-322 — the notice about a damaged index opens its repair.
  search_index_damaged: "#/observe?tab=overview&repair=indexes",
};

/** The page a notice of this kind opens. */
export function noticeDestination(notice: string | RaikerNotification): string {
  if (typeof notice === "string") return DESTINATIONS[notice] ?? NOTICE_RECORD;
  const subject = notice.subject_id;
  if (subject && /^[A-Za-z0-9_.:-]{1,256}$/.test(subject)) {
    if (notice.kind === "task_finished" || notice.kind === "task_failed") return `#/work?tab=tasks&task=${encodeURIComponent(subject)}`;
    if (["approval_pending", "critical_approval_pending", "question_pending"].includes(notice.kind)) return `#/approvals?item=${encodeURIComponent(subject)}`;
  }
  if (notice.kind === "search_index_damaged") return DESTINATIONS.search_index_damaged;
  return `${NOTICE_RECORD}&notice=${encodeURIComponent(notice.notification_id)}`;
}

export function noticeActionLabel(notice: RaikerNotification): string {
  const destination = noticeDestination(notice);
  if (destination.startsWith("#/work?tab=tasks")) return "Open task";
  if (destination.startsWith("#/approvals?item=")) return "Review approval";
  if (notice.kind === "search_index_damaged") return "Open repair";
  return "Open notification record";
}

export const NOTICE_SUBJECT_VIEWED = "raiker:notice-subject-viewed";
export interface NoticeSubject { kind: "task" | "approval"; id: string }
/** Emitted only after the owning detail successfully loads, not on a list visit. */
export function announceNoticeSubjectViewed(subject: NoticeSubject): void {
  window.dispatchEvent(new CustomEvent(NOTICE_SUBJECT_VIEWED, { detail: subject }));
}

/** The route part of an address: `#/tasks?task=t1` → `#/tasks`. */
function routeOf(hash: string): string {
  return hash.split("?")[0] ?? "";
}

/**
 * True when the page on screen is where this notice would take the owner, so
 * the page itself already shows what the notice says. Only kinds with a page
 * of their own qualify: the record lists every notice, and marking something
 * read because the owner happened to open the record would be a guess.
 */
export function answeredByPage(notification: RaikerNotification, hash: string): boolean {
  if (!notification.subject_id) return false;
  const path = routeOf(hash);
  const query = new URLSearchParams(hash.split("?", 2)[1] ?? "");
  if (["task_finished", "task_failed"].includes(notification.kind)) {
    return (path === "#/tasks" || (path === "#/work" && query.get("tab") === "tasks")) && query.get("task") === notification.subject_id;
  }
  return ["approval_pending", "critical_approval_pending", "question_pending"].includes(notification.kind)
    && path === "#/approvals" && query.get("item") === notification.subject_id;
}

/**
 * Kinds the approval card already presents on every page it stands on.
 *
 * The card is on every page but Approvals, and Approvals answers the notice
 * itself (BUG-309), so docking an approval notice would repeat what is on
 * screen — and covered page controls where it did. It stays unread: the bell
 * counts it and the record lists it, because seeing the card is not reading
 * the notice.
 */
const SHOWN_BY_APPROVAL_CARD = new Set(["approval_pending", "critical_approval_pending"]);

/** True when the approval card is the place this notice is already shown. */
export function shownByApprovalCard(notification: RaikerNotification): boolean {
  return SHOWN_BY_APPROVAL_CARD.has(notification.kind);
}

/** True on the record itself, where a docked notice would repeat a row. */
export function onNoticeRecord(hash: string): boolean {
  return routeOf(hash) === "#/observe" && hash.includes("tab=notifications");
}
