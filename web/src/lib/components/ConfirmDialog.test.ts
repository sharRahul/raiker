import { fireEvent, render, screen } from "@testing-library/svelte";
import { describe, expect, it } from "vitest";

import ConfirmDialog from "./ConfirmDialog.svelte";
import { askConfirm, askText } from "../confirm.svelte";

describe("QUI-F10 the one confirmation dialog", () => {
  it("names the action on its own button and resolves true only when confirmed", async () => {
    render(ConfirmDialog);
    const answer = askConfirm({ title: "Delete “Weekly review”?", body: "Its document is removed.", confirmLabel: "Delete", danger: true });
    const dialog = await screen.findByRole("dialog", { name: "Delete “Weekly review”?" });
    expect(dialog).toHaveTextContent("Its document is removed.");
    expect(screen.queryByRole("button", { name: "OK" })).not.toBeInTheDocument();
    await fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    await expect(answer).resolves.toBe(true);
  });

  it("Enter on the input confirms and Cancel declines", async () => {
    render(ConfirmDialog);
    const first = askText({ title: "Name this", confirmLabel: "Save", input: { label: "Name", value: "Alpha" } });
    await fireEvent.keyDown(await screen.findByLabelText("Name"), { key: "Enter" });
    await expect(first).resolves.toBe("Alpha");
    const second = askConfirm({ title: "Archive that?", confirmLabel: "Archive" });
    await fireEvent.click(await screen.findByRole("button", { name: "Cancel" }));
    await expect(second).resolves.toBe(false);
  });

  it("does not turn Enter on Cancel into confirmation", async () => {
    render(ConfirmDialog);
    const answer = askConfirm({ title: "Delete this?", confirmLabel: "Delete", danger: true });
    const cancel = await screen.findByRole("button", { name: "Cancel" });
    cancel.focus();
    await fireEvent.keyDown(cancel, { key: "Enter" });
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    // jsdom does not synthesize the native button click for Enter.
    await fireEvent.click(cancel);
    await expect(answer).resolves.toBe(false);
  });

  it("keeps a required input open on empty Enter and IME confirmation", async () => {
    render(ConfirmDialog);
    const answer = askText({ title: "Name this", confirmLabel: "Save", input: { label: "Name", required: true } });
    const input = await screen.findByLabelText("Name");
    await fireEvent.keyDown(input, { key: "Enter" });
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    await fireEvent.input(input, { target: { value: "Alpha" } });
    await fireEvent.keyDown(input, { key: "Enter", isComposing: true });
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    await fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await expect(answer).resolves.toBeNull();
  });

  it("initially focuses Cancel for a destructive action", async () => {
    render(ConfirmDialog);
    const answer = askConfirm({ title: "Delete this?", confirmLabel: "Delete", danger: true });
    const cancel = await screen.findByRole("button", { name: "Cancel" });
    expect(cancel).toHaveFocus();
    await fireEvent.click(cancel);
    await expect(answer).resolves.toBe(false);
  });

  it("asks for a few words in Raiker's own dialog and returns them (no window.prompt)", async () => {
    render(ConfirmDialog);
    const answer = askText({ title: "Reject this relationship?", confirmLabel: "Reject", input: { label: "Why is it incorrect?", value: "Wrong", required: true } });
    const dialog = await screen.findByRole("dialog", { name: "Reject this relationship?" });
    const field = screen.getByLabelText("Why is it incorrect?");
    expect(field).toHaveValue("Wrong");
    await fireEvent.input(field, { target: { value: "  Not the same person  " } });
    await fireEvent.click(screen.getByRole("button", { name: "Reject" }));
    await expect(answer).resolves.toBe("Not the same person");
    expect(dialog).not.toBeInTheDocument();
  });

  it("a required field cannot be confirmed empty, and Cancel returns null", async () => {
    render(ConfirmDialog);
    const answer = askText({ title: "Attach a folder", confirmLabel: "Attach", input: { label: "Full path", required: true } });
    await screen.findByRole("dialog", { name: "Attach a folder" });
    expect(screen.getByRole("button", { name: "Attach" })).toBeDisabled();
    await fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await expect(answer).resolves.toBeNull();
  });
});
