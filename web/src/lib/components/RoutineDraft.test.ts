// 06 §1 — a routine draft is edited in place, checked, and turned on only after the host agrees.
import { fireEvent, render, screen } from "@testing-library/svelte";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api, ApiError } from "../api";
import type { TaskView } from "../generated/apiContract";
import RoutineDraft from "./RoutineDraft.svelte";

afterEach(() => vi.restoreAllMocks());

const draft = (extra: Partial<TaskView> = {}) =>
  ({
    task_id: "task_1",
    title: "Weekly report",
    objective: "Summarise closed issues.",
    status: "draft",
    scheduled_at: null,
    recurrence: null,
    ...extra,
  }) as unknown as TaskView;

describe("RoutineDraft", () => {
  it("saves edits to the draft, which stays off", async () => {
    const update = vi.spyOn(api, "updateTaskDraft").mockResolvedValue(draft({ title: "Friday report" }));
    const onChanged = vi.fn();
    render(RoutineDraft, { props: { task: draft(), onChanged } });

    // At rest it is one row: no form until it is asked for.
    expect(screen.queryByLabelText("Name")).not.toBeInTheDocument();
    await fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    expect(screen.getByRole("button", { name: "Save draft" })).toBeDisabled();
    await fireEvent.input(screen.getByLabelText("Name"), { target: { value: "Friday report" } });
    await fireEvent.change(screen.getByLabelText("Repeat"), { target: { value: "weekly" } });
    await fireEvent.click(screen.getByRole("button", { name: "Save draft" }));

    expect(update).toHaveBeenCalledWith("task_1", expect.objectContaining({ title: "Friday report", recurrence: "weekly" }));
    expect(onChanged).toHaveBeenCalled();
    expect(await screen.findByText(/stays off until you turn it on/)).toBeInTheDocument();
  });

  it("drops unsaved edits when the form is cancelled", async () => {
    render(RoutineDraft, { props: { task: draft({ recurrence: "weekly" }) } });
    expect(screen.getByText("Off · Every week")).toBeInTheDocument();
    await fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    await fireEvent.input(screen.getByLabelText("Name"), { target: { value: "Something else" } });
    await fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    expect(screen.getByLabelText("Name")).toHaveValue("Weekly report");
  });

  it("lists what blocks it when the host refuses to turn it on", async () => {
    vi.spyOn(api, "activateTaskDraft").mockRejectedValue(new ApiError(409, "draft_blocked:model", "Request failed"));
    vi.spyOn(api, "taskDoctor").mockResolvedValue({
      task_id: "task_1",
      state: "blocked",
      checked_at: "2026-12-05T00:00:00Z",
      checks: [
        { key: "model", label: "Its model", state: "blocked", detail: "No model is chosen.", href: "#/models" },
        { key: "clock", label: "Clock", state: "ok", detail: "fine", href: null },
      ],
    });
    const onChanged = vi.fn();
    render(RoutineDraft, { props: { task: draft(), onChanged } });

    await fireEvent.click(screen.getByRole("button", { name: "Turn on" }));
    expect(await screen.findByText(/No model is chosen/)).toBeInTheDocument();
    expect(screen.queryByText(/fine/)).not.toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("Not turned on");
    expect(onChanged).not.toHaveBeenCalled();
  });

  it("hands back the live routine once turned on", async () => {
    const live = draft({ status: "queued" });
    vi.spyOn(api, "activateTaskDraft").mockResolvedValue(live);
    const onChanged = vi.fn();
    render(RoutineDraft, { props: { task: draft(), onChanged } });
    await fireEvent.click(screen.getByRole("button", { name: "Turn on" }));
    await vi.waitFor(() => expect(onChanged).toHaveBeenCalledWith(live));
  });
});
