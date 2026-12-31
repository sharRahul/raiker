/**
 * RU-07 — "don't ask again in this conversation" for one command.
 *
 * The answer makes a rule for exactly the command the approval shows, in its own
 * conversation (`POST /api/approvals/{id}/limit-rule`, `this_command`). It is
 * offered when, and only when, the command it shows can be read back as
 * exact words: plain arguments with no quoting, shell operators, globbing,
 * variables or redaction, and not cut short. Anything else is allowed once.
 */
import type { ApprovalView } from "./apiTypes";

const COMMAND_TOOLS = new Set(["shell"]);
/** A word with nothing a shell would reinterpret. */
const PLAIN_WORD = /^[A-Za-z0-9_./:=@%+,-]+$/;
const MAX_WORDS = 20;

/** Hours the answer lasts. */
export const GRANT_HOURS = 8;

/** The command as exact argument words, or null when it cannot be granted safely. */
export function grantableCommand(view: Pick<ApprovalView, "tool_name" | "target" | "session_id">): string[] | null {
  if (!COMMAND_TOOLS.has(view.tool_name) || !view.session_id) return null;
  const target = view.target.trim();
  if (!target || target.includes("…") || /\[redacted|\*\*\*/i.test(target)) return null;
  const words = target.split(" ");
  if (words.length > MAX_WORDS || words.some((word) => !PLAIN_WORD.test(word))) return null;
  return words;
}
