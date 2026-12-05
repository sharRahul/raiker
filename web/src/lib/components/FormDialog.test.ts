import { fireEvent, render, screen } from "@testing-library/svelte";
import { createRawSnippet } from "svelte";
import { describe, expect, it, vi } from "vitest";
import FormDialog from "./FormDialog.svelte";

const children = createRawSnippet(() => ({ render: () => `<input aria-label="Field" />` }));

describe("FormDialog busy policy", () => {
  it("closes on Close and Escape while idle", async () => {
    const onclose = vi.fn();
    render(FormDialog, { title: "Edit", onclose, children });
    await fireEvent.click(screen.getByRole("button", { name: "Close" }));
    await fireEvent(screen.getByRole("dialog", { hidden: true }), new Event("cancel", { cancelable: true }));
    expect(onclose).toHaveBeenCalledTimes(2);
  });

  it("stays open and says so while its change is in flight", async () => {
    const onclose = vi.fn();
    render(FormDialog, { title: "Edit", busy: true, onclose, children });
    expect(screen.getByRole("button", { name: "Close" })).toBeDisabled();
    expect(screen.getByRole("status")).toHaveTextContent("Saving changes…");
    const dialog = screen.getByRole("dialog", { hidden: true });
    await fireEvent(dialog, new Event("cancel", { cancelable: true }));
    await fireEvent.click(dialog);
    expect(onclose).not.toHaveBeenCalled();
  });
});
