// Review 07 §4 — maintenance is a preview first; only ticked changes apply.
import { fireEvent, render, screen } from "@testing-library/svelte";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../api";
import MemoryMaintenance from "./MemoryMaintenance.svelte";

afterEach(() => vi.restoreAllMocks());

const item = (memory_id: string, text: string, extra: Record<string, unknown> = {}) => ({
  memory_id, text, scope: "user", source: "owner", revision: `rev-${memory_id}`, expires_at: null, ...extra,
});

describe("MemoryMaintenance", () => {
  it("changes nothing until items are ticked, then applies only those", async () => {
    vi.spyOn(api, "memoryMaintenancePreview").mockResolvedValue({
      ok: true,
      duplicates: [{ keep: item("new", "Tea is oolong!"), merge: [item("old", "Tea is oolong.")] }],
      expired: [item("exp", "Parking pass", { expires_at: "2020-01-01T00:00:00Z" })],
    });
    const apply = vi.spyOn(api, "applyMemoryMaintenance").mockResolvedValue({ ok: true, applied: ["old"], skipped: [] });
    const onchanged = vi.fn();
    render(MemoryMaintenance, { props: { onchanged } });

    await fireEvent.click(screen.getByRole("button", { name: "Check memory" }));
    expect(await screen.findByText(/Keeps: “Tea is oolong!”/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Apply" })).toBeDisabled();
    expect(apply).not.toHaveBeenCalled();

    await fireEvent.click(screen.getByRole("checkbox", { name: /Merge “Tea is oolong\.”/ }));
    await fireEvent.click(screen.getByRole("button", { name: "Apply 1 change" }));

    expect(apply).toHaveBeenCalledWith({
      changes: [{ action: "merge", memory_id: "old", keep_id: "new", revision: "rev-old" }],
    });
    expect(await screen.findByText(/1 change applied/)).toBeInTheDocument();
    expect(onchanged).toHaveBeenCalled();
  });

  it("names a change skipped because the memory changed since the preview", async () => {
    vi.spyOn(api, "memoryMaintenancePreview").mockResolvedValue({
      ok: true, duplicates: [], expired: [item("exp", "Parking pass", { expires_at: "2020-01-01T00:00:00Z" })],
    });
    vi.spyOn(api, "applyMemoryMaintenance").mockResolvedValue({
      ok: true, applied: [], skipped: [{ memory_id: "exp", reason: "memory_changed_since_preview" }],
    });
    render(MemoryMaintenance);
    await fireEvent.click(screen.getByRole("button", { name: "Check memory" }));
    await fireEvent.click(await screen.findByRole("checkbox", { name: /Archive “Parking pass”/ }));
    await fireEvent.click(screen.getByRole("button", { name: "Apply 1 change" }));
    expect(await screen.findByText(/Skipped 1: it changed since you checked/)).toBeInTheDocument();
  });

  it("says when there is nothing to tidy", async () => {
    vi.spyOn(api, "memoryMaintenancePreview").mockResolvedValue({ ok: true, duplicates: [], expired: [] });
    render(MemoryMaintenance);
    await fireEvent.click(screen.getByRole("button", { name: "Check memory" }));
    expect(await screen.findByText(/Nothing to tidy/)).toBeInTheDocument();
  });
});
