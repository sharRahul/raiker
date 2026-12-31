import { fireEvent, render, screen } from "@testing-library/svelte";
import { describe, expect, it, vi } from "vitest";
import StepUpDialog from "./StepUpDialog.svelte";

describe("StepUpDialog", () => {
  it("blocks confirmation until a reason is provided", async () => {
    const onConfirm = vi.fn();
    render(StepUpDialog, {
      title: "Enable Shell commands",
      principal: "prin_owner", confirmLabel: "Enable",
      onConfirm,
      onCancel: vi.fn(),
    });
    const confirm = screen.getByRole("button", { name: /^enable$/i });
    expect(confirm).toBeDisabled();
    await fireEvent.input(screen.getByLabelText(/reason/i), { target: { value: "testing" } });
    expect(confirm).toBeEnabled();
    await fireEvent.click(confirm);
    expect(onConfirm).toHaveBeenCalledWith({
      reason: "testing",
      confirmationToken: null,
      threatAck: false,
    });
  });

  it("requires the Tier-2 confirmation token and threat ack when asked", async () => {
    const onConfirm = vi.fn();
    render(StepUpDialog, {
      title: "Enable Shell commands",
      principal: "prin_owner", confirmLabel: "Enable",
      requireToken: true,
      requireThreatAck: true,
      onConfirm,
      onCancel: vi.fn(),
    });
    const confirm = screen.getByRole("button", { name: /^enable$/i });
    await fireEvent.input(screen.getByLabelText(/reason/i), { target: { value: "why" } });
    expect(confirm).toBeDisabled();
    await fireEvent.input(screen.getByLabelText(/confirmation token/i), { target: { value: "tok" } });
    expect(confirm).toBeDisabled();
    await fireEvent.click(screen.getByRole("checkbox"));
    expect(confirm).toBeEnabled();
    await fireEvent.click(confirm);
    expect(onConfirm).toHaveBeenCalledWith({ reason: "why", confirmationToken: "tok", threatAck: true });
  });

  it("explains that any phrase is a recorded intent confirmation", () => {
    render(StepUpDialog, {
      title: "Enable Shell commands",
      principal: "prin_owner", confirmLabel: "Enable",
      requireToken: true,
      onConfirm: vi.fn(),
      onCancel: vi.fn(),
    });

    expect(
      screen.getByText("Type any phrase to confirm you intend this change. It is recorded with your decision."),
    ).toBeInTheDocument();
  });

  it("names the acting principal and cancels on Escape", async () => {
    const onCancel = vi.fn();
    render(StepUpDialog, {
      title: "Disable gate",
      principal: "prin_owner", confirmLabel: "Enable",
      onConfirm: vi.fn(),
      onCancel,
    });
    expect(screen.getByText("prin_owner")).toBeInTheDocument();
    await fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
    expect(onCancel).toHaveBeenCalled();
  });

  it("ignores Escape while the change is being applied", async () => {
    const onCancel = vi.fn();
    render(StepUpDialog, { title: "Disable gate", principal: "prin_owner", confirmLabel: "Enable", busy: true, onConfirm: vi.fn(), onCancel });
    await fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
    expect(onCancel).not.toHaveBeenCalled();
  });

  it("keeps Tab inside the dialog and wraps at both ends", async () => {
    // jsdom lays nothing out; give every element a box so it counts as visible.
    const rects = vi.spyOn(Element.prototype, "getClientRects").mockReturnValue([{}] as unknown as DOMRectList);
    try {
      const outside = document.createElement("button");
      outside.textContent = "Background";
      document.body.prepend(outside);
      render(StepUpDialog, { title: "Disable gate", principal: "prin_owner", confirmLabel: "Enable", onConfirm: vi.fn(), onCancel: vi.fn() });
      const reason = screen.getByLabelText(/reason/i);
      await fireEvent.input(reason, { target: { value: "why" } });
      const confirm = screen.getByRole("button", { name: /^enable$/i });
      confirm.focus();
      await fireEvent.keyDown(confirm, { key: "Tab" });
      expect(document.activeElement).toBe(reason);
      await fireEvent.keyDown(reason, { key: "Tab", shiftKey: true });
      expect(document.activeElement).toBe(confirm);
      outside.focus();
      expect(screen.getByRole("dialog").contains(document.activeElement)).toBe(true);
      outside.remove();
    } finally {
      rects.mockRestore();
    }
  });
});
