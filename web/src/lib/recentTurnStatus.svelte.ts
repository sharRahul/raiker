import { SvelteMap } from "svelte/reactivity";

type Turn = {
  streaming: boolean;
  error: string | null;
  response: { status: string; turn_id: string } | null;
};

export const recentTurnStatus = new SvelteMap<string, { label: string; turnId?: string }>();

export function recordRecentTurnStatus(sessionId: string, turns: Turn[]) {
  if (!turns.length) return;
  const pending = turns.findLast((turn) => turn.response?.status === "needs_approval");
  const latest = turns[turns.length - 1];
  const result = turns.some((turn) => turn.streaming)
    ? { label: "Running", turnId: turns.findLast((turn) => turn.streaming)?.response?.turn_id }
    : pending ? { label: "Waiting for approval", turnId: pending.response?.turn_id }
    : latest.error || latest.response?.status === "failed"
      ? { label: "Failed", turnId: latest.response?.turn_id }
      : null;
  if (result) recentTurnStatus.set(sessionId, result);
  else recentTurnStatus.delete(sessionId);
}
