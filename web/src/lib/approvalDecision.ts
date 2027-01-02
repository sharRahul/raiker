/**
 * What an approval asks, in one plain question, and the exact thing it is about.
 *
 * The question comes from the tool, the subject from the approval's own
 * arguments: the whole command, address or path, never shortened, because it is
 * what the owner is agreeing to. A tool with no such subject returns none and
 * the card keeps its details open instead of guessing at one.
 */
import { humanize } from "./format";
import { mcpToolLabel } from "./limitRules";

export interface DecideOptions {
  /** What the owner wants done instead, on a no. Handed to the parked turn. */
  feedback?: string;
  /** Runs once the decision is recorded and before the turn continues. */
  kept?: () => Promise<void>;
}

/** Why an allowed action failed, in the words that follow "it did not succeed". */
export function failedBecause(reasonCode: string | null): string {
  const code = (reasonCode ?? "").replace(/^target_not_executed:/, "");
  if (code === "command_timed_out") return "it reached its time limit";
  const exit = /^exit_code:(-?\d+)$/.exec(code);
  return exit ? `exit code ${exit[1]}` : humanize(code || "no reason given").toLowerCase();
}

/** Said before the answer: the command's own words do not show that it stays running. */
export const BACKGROUND_NOTE = "Keeps running in the background until it ends or you stop it, for up to 2 hours.";

export interface ApprovalAsk {
  question: string;
  subject: string | null;
  /** The subject is words to read, not code. */
  prose: boolean;
}

const COMMANDS = new Set(["shell", "run_command", "shell_command"]);

function text(value: unknown): string | null {
  if (typeof value === "string" && value.trim() !== "") return value.trim();
  if (Array.isArray(value) && value.length > 0 && value.every((item) => typeof item === "string")) return value.join(" ");
  return null;
}

export function approvalAsk(tool: string, args: Record<string, unknown> | null | undefined): ApprovalAsk {
  const from = args ?? {};
  const first = (...keys: string[]) => keys.map((key) => text(from[key])).find((value) => value !== null) ?? null;
  if (COMMANDS.has(tool)) return { question: "Allow Raiker to run this command?", subject: first("command", "argv", "cmd"), prose: false };
  if (tool === "memory_write") return { question: "Save this to memory?", subject: first("text"), prose: true };
  if (tool === "write_file") return { question: "Allow Raiker to write this file?", subject: first("path", "file_path"), prose: false };
  if (tool === "apply_patch") return { question: "Allow Raiker to make this edit?", subject: first("path", "file_path"), prose: false };
  const address = first("url", "endpoint_url", "endpoint");
  if (address !== null) return { question: "Allow Raiker to open this address?", subject: address, prose: false };
  if (tool.startsWith("mcp__")) return { question: `Allow Raiker to use ${mcpToolLabel(tool)}?`, subject: null, prose: false };
  return { question: `Allow this: ${humanize(tool).toLowerCase()}?`, subject: first("path", "file_path"), prose: false };
}
