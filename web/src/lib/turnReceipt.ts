/**
 * QUI-F16 — a turn's receipt in one line, and in parts for its expanded view.
 *
 * "Claude Haiku 4.5 · ≈ $0.0143 · 2 files read · 1 change (approved 10:41) ·
 * nothing else left this computer". Every part comes from the receipt the
 * runtime built from the turn's audit events; this only words it.
 */
import type { TaskReceipt, TurnReceipt } from "./generated/apiContract";
import { formatCost } from "./contextPresentation";
import { localTime, providerName } from "./format";
import { modelName } from "./modelPresentation";

function plural(count: number, noun: string): string {
  if (count === 1) return `1 ${noun}`;
  return `${count} ${/[^aeiou]y$/.test(noun) ? `${noun.slice(0, -1)}ies` : `${noun}s`}`;
}

function at(iso: string): string {
  const parsed = new Date(iso);
  return Number.isNaN(parsed.getTime()) ? iso : localTime(parsed, { hour: "2-digit", minute: "2-digit" });
}

/** MD-5 — why the first candidate did not answer, in a few words. */
const FALLBACK_REASONS: Record<string, string> = {
  provider_rate_limited: "was rate-limited",
  provider_subscription_limit_reached: "had reached its usage limit",
  provider_quota_exhausted: "had no credit left",
  provider_timeout: "timed out",
  provider_auth_failed: "rejected its key",
  provider_unavailable: "was unavailable",
  provider_connection_failed: "could not be reached",
  provider_context_exceeded: "could not fit the conversation",
};

/** "Anthropic was rate-limited", or null when no fallback answered. */
export function fallbackReason(receipt: TurnReceipt): string | null {
  const fallback = receipt.fallback;
  if (!fallback) return null;
  const base = fallback.reason.split(":", 1)[0];
  return `${providerName(fallback.after_provider)} ${FALLBACK_REASONS[base] ?? "failed"}`;
}

/** "48 tok/s" — streamed output speed, first token to finish — or null when unmeasured. */
export function tokensPerSecond(receipt: Pick<TurnReceipt, "tokens_per_second">): string | null {
  const rate = receipt.tokens_per_second;
  if (rate === null || rate === undefined || !(rate > 0)) return null;
  return `${rate >= 100 ? Math.round(rate) : rate.toFixed(rate >= 10 ? 0 : 1)} tok/s`;
}

const STAGES: Record<TurnReceipt["stages"][number]["stage"], string> = {
  model_load: "loading the model",
  prompt: "reading the prompt",
  waiting: "waiting for the first word",
  file_read: "reading files",
  tools: "other tools",
  writing: "writing",
};

export function duration(ms: number): string {
  if (ms < 1000) return `${ms} ms`;
  if (ms < 59_950) return `${(ms / 1000).toFixed(1)} s`;
  const seconds = Math.round(ms / 1000);
  return `${Math.floor(seconds / 60)} min ${seconds % 60} s`;
}

type Timed = Pick<TurnReceipt, "duration_ms" | "tokens_per_second">;

/** "12.4 s · 38 tok/s" under a finished answer, or null when nothing was measured. */
export function speedLine(receipt: Timed): string | null {
  const parts = [receipt.duration_ms ? duration(receipt.duration_ms) : null, tokensPerSecond(receipt)];
  return parts.filter((part) => part !== null).join(" · ") || null;
}

/** The same in words, for the tooltip and a screen reader. */
export function speedSentence(receipt: Timed): string | null {
  const speed = tokensPerSecond(receipt)?.replace("tok/s", "tokens a second");
  if (receipt.duration_ms) {
    return `Took ${duration(receipt.duration_ms)}, without time spent waiting for you.${speed ? ` Written at ${speed}.` : ""}`;
  }
  return speed ? `Written at ${speed}.` : null;
}

/** "4.0 s loading the model, 9.0 s reading the prompt, …", or null when nothing was timed. */
export function stageLine(receipt: TurnReceipt): string | null {
  if (receipt.stages.length === 0) return null;
  const parts = receipt.stages.map((row) => `${duration(row.ms)} ${STAGES[row.stage]}`);
  const reported = receipt.stages.some((row) => row.reported);
  return `${parts.join(", ")}.${reported ? " The model's server reported its loading and prompt times; Raiker measured the rest." : ""}`;
}

const READ_FAILURES: Record<string, string> = {
  not_found: "not found",
  not_file: "is a folder",
  binary_file: "is not text",
  denied: "not permitted",
};

/** "READM.md: not found, tried 2 times" for each read that did not happen. */
export function failedReadLines(receipt: TurnReceipt): string[] {
  return receipt.failed_reads.map((read) => {
    const why = READ_FAILURES[read.reason] ?? read.reason.replaceAll("_", " ");
    return `${read.path || "A file"}: ${why}${read.times > 1 ? `, tried ${read.times} times` : ""}`;
  });
}

function toolsetLine(toolset: NonNullable<TurnReceipt["toolset"]>): string {
  return toolset.problem
    ? `${toolset.name || "The chosen toolset"} could not be read, so no optional tools were offered.`
    : `Limited to ${toolset.name}`;
}

function failedReadCount(receipt: TurnReceipt): string | null {
  const count = receipt.failed_reads.reduce((sum, read) => sum + read.times, 0);
  return count > 0 ? `${plural(count, "file read")} failed` : null;
}

export function receiptParts(receipt: TurnReceipt): string[] {
  const parts: string[] = [];
  if (receipt.model) {
    const why = fallbackReason(receipt);
    parts.push(why ? `${modelName(receipt.model)} (fallback: ${why})` : modelName(receipt.model));
  }
  // The summary line carries what an owner glances for: the model, and the
  // cost when there is one. "No charge", "cost not known" and "nothing else
  // left this computer" are the normal case and stay in the expanded rows;
  // anything unusual (a fallback, a change, another destination) stays here.
  const speed = speedLine(receipt);
  if (speed) parts.push(speed);
  if (receipt.cost_basis === "priced" && receipt.cost_usd !== null) {
    parts.push(`≈ ${formatCost(String(receipt.cost_usd), "USD") ?? `$${receipt.cost_usd}`}`);
  }
  const reads = Object.entries(receipt.reads).map(([noun, count]) => `${plural(count, noun)} read`);
  parts.push(...reads);
  const failed = failedReadCount(receipt);
  if (failed) parts.push(failed);
  if (receipt.changes.length > 0) {
    const approved = receipt.changes.filter((change) => change.approved_at !== null);
    const last = approved.at(-1)?.approved_at;
    const label = receipt.changes.length === 1 ? receipt.changes[0].label : plural(receipt.changes.length, "change");
    parts.push(last ? `${label} (approved ${at(last)})` : label);
  }
  if (receipt.left_computer.length > 0) {
    parts.push(`also reached ${receipt.left_computer.join(", ")}`);
  }
  if (parts.length === 0) parts.push("Details");
  return parts;
}

export function receiptLine(receipt: TurnReceipt): string {
  return receiptParts(receipt).join(" · ");
}

/** The expanded rows: what each part means, in a sentence. */
export function receiptRows(receipt: TurnReceipt): { label: string; value: string }[] {
  const rows: { label: string; value: string }[] = [];
  const provider = receipt.provider ? ` (${providerName(receipt.provider)})` : "";
  rows.push({ label: "Model", value: receipt.model ? `${modelName(receipt.model)}${provider}` : "Not recorded" });
  if (receipt.toolset) rows.push({ label: "Toolset", value: toolsetLine(receipt.toolset) });
  const why = fallbackReason(receipt);
  if (why) rows.push({ label: "Fallback", value: `Answered by a fallback because ${why}.` });
  if (receipt.duration_ms) rows.push({ label: "Time taken", value: `${duration(receipt.duration_ms)}, without time spent waiting for you.` });
  const speed = tokensPerSecond(receipt);
  if (speed) {
    rows.push({
      label: "Speed",
      value: `${speed.replace("tok/s", "tokens a second")} while writing${receipt.output_tokens > 0 ? `, ${receipt.output_tokens.toLocaleString()} tokens in all` : ""}.`,
    });
  }
  rows.push({
    label: "Cost",
    value:
      receipt.cost_basis === "priced" && receipt.cost_usd !== null
        ? `About ${formatCost(String(receipt.cost_usd), "USD")}, from the tokens the provider reported`
        : receipt.cost_basis === "free"
          ? "No charge: this model is not billed per token"
          : "Not known: Raiker has no price for this model",
  });
  const reads = Object.entries(receipt.reads).map(([noun, count]) => plural(count, noun));
  rows.push({ label: "Read", value: reads.length > 0 ? reads.join(", ") : "Nothing" });
  if (receipt.files.length > 0) rows.push({ label: "Files opened", value: receipt.files.join(", ") });
  const failed = failedReadLines(receipt);
  if (failed.length > 0) rows.push({ label: "Reads that failed", value: failed.join("; ") });
  const time = stageLine(receipt);
  if (time) rows.push({ label: "Where the time went", value: time });
  rows.push({
    label: "Changed or sent",
    value:
      receipt.changes.length > 0
        ? receipt.changes
            .map((change) => (change.approved_at ? `${change.label}, approved ${at(change.approved_at)}` : `${change.label}, needed no approval`))
            .join("; ")
        : "Nothing",
  });
  rows.push({
    label: "Left this computer",
    value: receipt.local
      ? receipt.left_computer.length > 0
        ? receipt.left_computer.join(", ")
        : "Nothing"
      : [`The conversation, to ${receipt.provider ? providerName(receipt.provider) : "the model's provider"}`, ...receipt.left_computer].join("; "),
  });
  return rows;
}

/** A task's receipt in the shape of one turn's, so both read the same way. */
function asTurn(receipt: TaskReceipt): TurnReceipt {
  return {
    turn_id: receipt.task_id,
    model: receipt.models[0] ?? null,
    provider: null,
    local: receipt.local,
    fallback: null,
    cost_usd: receipt.cost_usd,
    cost_basis: receipt.cost_basis,
    reads: receipt.reads,
    changes: receipt.changes,
    left_computer: receipt.left_computer,
    output_tokens: 0,
    duration_ms: receipt.duration_ms,
    tokens_per_second: receipt.tokens_per_second,
    // Timing and failed reads are read on the turn they belong to.
    stages: [],
    files: [],
    failed_reads: [],
    // A toolset belongs to one turn; a task's turns may have had several.
    toolset: null,
  };
}

/** QUI-F16 for a task: "Across 3 turns · Claude Haiku 4.5 · ≈ $0.03 · …". */
export function taskReceiptLine(receipt: TaskReceipt): string {
  if (receipt.turns === 0) return "Nothing has run yet.";
  const parts = receiptParts(asTurn(receipt));
  if (receipt.models.length > 1) parts[0] = receipt.models.map(modelName).join(" + ");
  return [`Across ${plural(receipt.turns, "turn")}`, ...parts].join(" · ");
}

export function taskReceiptRows(receipt: TaskReceipt): { label: string; value: string }[] {
  const rows = receiptRows(asTurn(receipt));
  if (receipt.models.length > 1) rows[0] = { label: "Models", value: receipt.models.map(modelName).join(", ") };
  return rows;
}

/**
 * The one-line turn summary: only what the turn
 * did. The model is named only when a fallback answered (it is otherwise in the
 * message box, once); time and speed sit beside the answer's actions. Empty for
 * a plain answer, which then has no footer at all.
 */
export function turnSummaryParts(receipt: TurnReceipt): string[] {
  const parts: string[] = [];
  const why = fallbackReason(receipt);
  if (why && receipt.model) parts.push(`${modelName(receipt.model)} answered (fallback: ${why})`);
  // An ordinary set is in the expanded rows; one that failed explains the answer.
  if (receipt.toolset?.problem) parts.push("no optional tools: the toolset could not be read");
  parts.push(...Object.entries(receipt.reads).map(([noun, count]) => `${plural(count, noun)} read`));
  const failed = failedReadCount(receipt);
  if (failed) parts.push(failed);
  if (receipt.changes.length > 0) {
    const last = receipt.changes.filter((change) => change.approved_at !== null).at(-1)?.approved_at;
    const label = receipt.changes.length === 1 ? receipt.changes[0].label : plural(receipt.changes.length, "change");
    parts.push(last ? `${label} (approved ${at(last)})` : label);
  }
  if (receipt.left_computer.length > 0) parts.push(`also reached ${receipt.left_computer.join(", ")}`);
  return parts;
}
