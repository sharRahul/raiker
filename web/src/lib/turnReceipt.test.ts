import { describe, expect, it } from "vitest";

import type { TurnReceipt } from "./generated/apiContract";
import { failedReadLines, receiptLine, receiptRows, stageLine, taskReceiptLine, turnSummaryParts } from "./turnReceipt";

const base: TurnReceipt = {
  turn_id: "t1",
  model: "claude-haiku-4-5-20251001",
  provider: "anthropic",
  local: false,
  fallback: null,
  cost_usd: 0.0143,
  cost_basis: "priced",
  reads: { file: 2 },
  changes: [],
  left_computer: [],
  output_tokens: 110,
  tokens_per_second: null,
  duration_ms: null,
  stages: [],
  files: [],
  failed_reads: [],
  toolset: null,
};

describe("QUI-F16 task receipt", () => {
  it("says a fallback answered and why (MD-5)", () => {
    const receipt: TurnReceipt = {
      ...base,
      model: "llama3:latest",
      provider: "ollama",
      fallback: { after_provider: "anthropic", reason: "provider_rate_limited" },
    };
    expect(receiptLine(receipt)).toMatch(/^Llama 3:latest \(fallback: Anthropic was rate-limited\) · /i);
    expect(receiptRows(receipt)).toContainEqual({
      label: "Fallback",
      value: "Answered by a fallback because Anthropic was rate-limited.",
    });
  });

  it("says model, cost and reads, and leaves the normal case to the rows", () => {
    expect(receiptLine(base)).toBe("Haiku 4.5 · ≈ $0.0143 · 2 files read");
  });

  it("counts memories, not memorys", () => {
    expect(receiptLine({ ...base, reads: { memory: 4 } })).toContain("4 memories read");
    expect(receiptLine({ ...base, reads: { memory: 1 } })).toContain("1 memory read");
  });

  it("names a change with its approval time and the services reached", () => {
    const line = receiptLine({
      ...base,
      reads: {},
      changes: [{ label: "Send email", approved_at: "2026-10-24T10:41:00Z" }],
      left_computer: ["Gmail"],
    });
    expect(line).toMatch(/^Haiku 4\.5 · ≈ \$0\.0143 · Send email \(approved \d{1,2}:\d{2}( [AP]M)?\) · also reached Gmail$/i);
  });

  it("never calls an unpriced billable model free, and says so in the rows", () => {
    const unknown = { ...base, cost_usd: null, cost_basis: "unknown" as const };
    expect(receiptLine(unknown)).not.toContain("$");
    expect(receiptRows(unknown).find((row) => row.label === "Cost")?.value).toBe(
      "Not known: Raiker has no price for this model",
    );
    const local = { ...base, model: "llama3", provider: "ollama", local: true, cost_usd: null, cost_basis: "free" as const };
    expect(receiptLine(local)).toBe("Llama 3 · 2 files read");
    expect(receiptRows(local).find((row) => row.label === "Cost")?.value).toBe(
      "No charge: this model is not billed per token",
    );
  });

  it("says in the expanded rows that the conversation went to the provider", () => {
    const rows = receiptRows(base);
    expect(rows.find((row) => row.label === "Left this computer")?.value).toBe("The conversation, to Anthropic");
    expect(rows.find((row) => row.label === "Changed or sent")?.value).toBe("Nothing");
  });
});

describe("QUI-F16 a task's receipt", () => {
  it("says how many turns it adds up and names every model", () => {
    const line = taskReceiptLine({
      task_id: "task_1",
      turns: 3,
      models: ["claude-haiku-4-5", "claude-sonnet-4-5"],
      local: false,
      cost_usd: 0.03,
      cost_basis: "priced",
      reads: { "web page": 3 },
      changes: [],
      left_computer: ["the web"],
      duration_ms: 65_000,
      tokens_per_second: 41.6,
    });
    expect(line).toContain("1 min 5 s · 42 tok/s");
    expect(line.startsWith("Across 3 turns · ")).toBe(true);
    expect(line).toContain(" + ");
    expect(line).toContain("3 web pages read");
  });

  it("says plainly when nothing has run", () => {
    expect(
      taskReceiptLine({ task_id: "t", turns: 0, models: [], local: false, cost_usd: null, cost_basis: "free", reads: {}, changes: [], left_computer: [], duration_ms: null, tokens_per_second: null }),
    ).toBe("Nothing has run yet.");
  });
});

describe("tokens per second at the end of a turn", () => {
  it("joins the receipt line after the model and explains itself in the rows", () => {
    const fast = { ...base, tokens_per_second: 48.26, output_tokens: 312 };
    expect(receiptLine(fast)).toBe("Haiku 4.5 · 48 tok/s · ≈ $0.0143 · 2 files read");
    expect(receiptRows(fast)).toContainEqual({ label: "Speed", value: "48 tokens a second while writing, 312 tokens in all." });
  });
  it("shows one decimal below ten and nothing when unmeasured", () => {
    expect(receiptLine({ ...base, tokens_per_second: 7.44 })).toContain("7.4 tok/s");
    expect(receiptLine(base)).not.toContain("tok/s");
  });
});

describe("the one-line turn summary (no footer on a plain answer)", () => {
  it("is empty for an answer that read, changed and sent nothing", () => {
    expect(turnSummaryParts({ ...base, reads: {} })).toEqual([]);
  });
  it("names what the turn did, without the model, speed or cost", () => {
    const line = turnSummaryParts({ ...base, tokens_per_second: 40 }).join(" · ");
    expect(line).toBe("2 files read");
  });
  it("names the model only when a fallback answered", () => {
    const parts = turnSummaryParts({
      ...base, reads: {}, model: "llama3:latest",
      fallback: { after_provider: "anthropic", reason: "provider_rate_limited" },
    });
    expect(parts[0]).toMatch(/answered \(fallback: Anthropic was rate-limited\)$/);
  });
});

describe("slow turns and failed reads", () => {
  it("separates a slow model from a read that keeps failing", () => {
    const receipt: TurnReceipt = {
      ...base,
      reads: {},
      stages: [
        { stage: "model_load", ms: 4000, reported: true },
        { stage: "file_read", ms: 12, reported: false },
      ],
      failed_reads: [{ path: "READM.md", reason: "not_found", times: 2, suggestions: ["app/README.md"] }],
    };
    expect(stageLine(receipt)).toContain("4.0 s loading the model, 12 ms reading files.");
    expect(failedReadLines(receipt)).toEqual(["READM.md: not found, tried 2 times"]);
    expect(turnSummaryParts(receipt)).toContain("2 file reads failed");
  });

  it("says nothing about time when nothing was timed", () => {
    expect(stageLine(base)).toBeNull();
    expect(receiptRows(base).map((row) => row.label)).not.toContain("Time");
  });

  it("names the toolset a turn was limited to, and explains one that failed", () => {
    const limited = { ...base, toolset: { name: "Research", problem: null } };
    expect(receiptRows(limited)).toContainEqual({ label: "Toolset", value: "Limited to Research" });
    expect(turnSummaryParts(limited).join(" ")).not.toContain("tools");
    const gone = { ...base, toolset: { name: "", problem: "missing" } };
    expect(receiptRows(gone).find((row) => row.label === "Toolset")?.value).toContain("no optional tools were offered");
    expect(turnSummaryParts(gone).join(" ")).toContain("no optional tools");
    expect(receiptRows(base).some((row) => row.label === "Toolset")).toBe(false);
  });
});
