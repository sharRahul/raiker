import { render, screen, within } from "@testing-library/svelte";
import { describe, expect, it } from "vitest";
import type { TaskView } from "../generated/apiContract";
import TaskBoard from "./TaskBoard.svelte";

const task = (id: string, phase: string): TaskView =>
  ({ task_id: id, title: id, phase, updated_at: "2026-12-29T10:00:00Z", results_unseen: phase === "completed" ? 2 : 0 }) as TaskView;

describe("TaskBoard", () => {
  it("puts every task in exactly one column and links to its own page", () => {
    const phases = ["not_started", "scheduled", "queued", "running", "waiting", "completed", "failed", "stopped"];
    render(TaskBoard, { tasks: phases.map((phase) => task(phase, phase)) });
    expect(screen.getAllByRole("link")).toHaveLength(phases.length);
    const waiting = screen.getByRole("region", { name: /Waiting/ });
    expect(within(waiting).getByRole("link", { name: /waiting/ })).toHaveAttribute("href", expect.stringContaining("waiting"));
    expect(within(screen.getByRole("region", { name: /Finished/ })).getByText(/2 new/)).toBeInTheDocument();
  });
});
