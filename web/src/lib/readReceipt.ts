import { api } from "./api";
import type { TurnReceipt } from "./generated/apiContract";

/** One request when the answer's row and its summary ask for the same receipt at once. */
const asking = new Map<string, Promise<TurnReceipt>>();

export function readReceipt(sessionId: string, turnId: string): Promise<TurnReceipt> {
  const key = `${sessionId}/${turnId}`;
  const current = asking.get(key) ?? api.turnReceipt(sessionId, turnId).finally(() => asking.delete(key));
  asking.set(key, current);
  return current;
}
