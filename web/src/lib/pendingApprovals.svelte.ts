/**
 * The decisions waiting now, as the shell last read them.
 *
 * `ApprovalAlerts` already reads the queue for every page. Whatever else needs
 * to know that a conversation is waiting reads it here, so a second reader
 * never means a second poll.
 */
import type { ApprovalView } from "./apiTypes";

/** `items` is null until the first read; `reads` counts the ones that answered. */
export const pendingApprovals = $state<{ items: ApprovalView[] | null; reads: number }>({ items: null, reads: 0 });

export function publishPendingApprovals(items: ApprovalView[]): void {
  pendingApprovals.items = items;
  pendingApprovals.reads += 1;
}

/** The decision a conversation is waiting on, in the order it was asked. */
export function pendingFor(sessionId: string): ApprovalView | null {
  return pendingApprovals.items?.find((item) => item.session_id === sessionId && !item.is_expired) ?? null;
}

/** A question is answered in its conversation; anything else is approved. */
export function waitingWords(approval: Pick<ApprovalView, "tool_name">): string {
  return approval.tool_name === "ask_owner_question" ? "Waiting for your answer" : "Waiting for approval";
}
