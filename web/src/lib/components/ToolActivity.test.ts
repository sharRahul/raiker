import { fireEvent, render, screen } from "@testing-library/svelte";
import { describe, expect, it } from "vitest";

import ToolActivity from "./ToolActivity.svelte";
import type { ToolCallRow } from "../chatPresentation";

const WAITING: ToolCallRow = {
  actionId: "act_1",
  toolName: "write_file",
  family: "file-write",
  label: "Write file",
  action: "notes.md",
  state: "waiting",
  reasons: [],
};

describe("ToolActivity — an approval that expired (RT-QUI-31)", () => {
  it("reads waiting while the approval can still be decided", () => {
    render(ToolActivity, { rows: [WAITING] });
    expect(screen.getByText("waiting for your decision")).toBeInTheDocument();
  });

  it("reads not done once the approval expired with no decision", () => {
    render(ToolActivity, { rows: [WAITING], expiredActions: new Set(["act_1"]) });
    expect(screen.queryByText("waiting for your decision")).toBeNull();
    expect(screen.getByText("not done — no decision")).toBeInTheDocument();
  });

  it("reads not done on a reopened conversation, where the sweep settled the row as failed", () => {
    render(ToolActivity, { rows: [{ ...WAITING, state: "failed" }], expiredActions: new Set(["act_1"]) });
    expect(screen.getByText("not done — no decision")).toBeInTheDocument();
  });
});

it("collapses completed calls while leaving decisions and failures visible", async () => {
  render(ToolActivity, { rows: [
    { ...WAITING, actionId: "read1", label: "Read report", state: "success" },
    { ...WAITING, actionId: "read2", label: "Read notes", state: "success" },
    WAITING,
    { ...WAITING, actionId: "failed", label: "Check output", state: "failed", reasons: ["file missing"] },
  ] });
  const summary = screen.getByText("2 steps · edited 2 files");
  const details = summary.closest("details");
  expect(details).not.toHaveAttribute("open");
  expect(screen.getByText("waiting for your decision").closest("details")).toBeNull();
  expect(screen.getByText("Check output").closest("details")).toBeNull();
  await fireEvent.click(summary);
  expect(details).toHaveAttribute("open");
});

it("names the folded steps by kind, in the order they first ran", async () => {
  const { stepsSummary } = await import("../chatPresentation");
  expect(stepsSummary(["file-read", "shell", "file-read"])).toBe("3 steps · read 2 files, ran 1 command");
  expect(stepsSummary(["question", "question", "question"])).toBe("3 steps · asked 3 questions");
  expect(stepsSummary(["memory"])).toBe("1 step · used memory");
  expect(stepsSummary(["unknown-kind"])).toBe("1 step · used 1 tool");
});
