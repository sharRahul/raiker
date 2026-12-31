import { render, screen, waitFor } from "@testing-library/svelte";
import { fireEvent } from "@testing-library/dom";
import { describe, expect, it, vi } from "vitest";
import AddDialogHarness from "./AddDialogHarness.test.svelte";

describe("AddDialog (QUI-L04)", () => {
  it("opens on search, categories and one card per option", () => {
    render(AddDialogHarness);
    expect(screen.getByRole("heading", { name: "Add connection" })).toBeInTheDocument();
    expect(screen.getByRole("searchbox", { name: "Search services" })).toBeInTheDocument();
    expect(screen.getByRole("group", { name: "Categories" })).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: /Gmail|Slack|GitHub/ })).toHaveLength(3);
  });

  it("filters by search and by category", async () => {
    render(AddDialogHarness);
    await fireEvent.input(screen.getByRole("searchbox"), { target: { value: "email" } });
    expect(screen.getByRole("button", { name: /Gmail/ })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Slack/ })).not.toBeInTheDocument();
    await fireEvent.input(screen.getByRole("searchbox"), { target: { value: "" } });
    await fireEvent.click(screen.getByRole("button", { name: "Code" }));
    expect(screen.getByRole("button", { name: /GitHub/ })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Gmail/ })).not.toBeInTheDocument();
  });

  it("opens on the category a link named", () => {
    render(AddDialogHarness, { props: { startCategory: "Chat" } });
    expect(screen.getByRole("button", { name: "Chat", pressed: true })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Slack/ })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Gmail/ })).not.toBeInTheDocument();
  });

  it("shows only the chosen option's steps, with a way back", async () => {
    render(AddDialogHarness);
    await fireEvent.click(screen.getByRole("button", { name: /Slack/ }));
    expect(screen.getByText("Steps for Slack")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Slack" })).toBeInTheDocument();
    expect(screen.queryByRole("searchbox")).not.toBeInTheDocument();
    await fireEvent.click(screen.getByRole("button", { name: "Back" }));
    expect(screen.getByRole("searchbox")).toBeInTheDocument();
  });

  it("is not a top-layer dialog, so a window a step opens can stand over it", () => {
    render(AddDialogHarness);
    const dialog = screen.getByRole("dialog", { name: "Add connection" });
    expect(dialog.tagName).not.toBe("DIALOG");
    expect(dialog).toHaveAttribute("aria-modal", "true");
  });

  it("goes back a step on Escape, then closes", async () => {
    const onclose = vi.fn();
    render(AddDialogHarness, { props: { onclose } });
    await fireEvent.click(screen.getByRole("button", { name: /Slack/ }));
    await fireEvent.keyDown(window, { key: "Escape" });
    expect(screen.getByRole("searchbox")).toBeInTheDocument();
    expect(onclose).not.toHaveBeenCalled();
    await fireEvent.keyDown(window, { key: "Escape" });
    expect(onclose).toHaveBeenCalledTimes(1);
  });

  it("closes from its close button", async () => {
    const onclose = vi.fn();
    render(AddDialogHarness, { props: { onclose } });
    await fireEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(onclose).toHaveBeenCalledTimes(1);
  });

  it("wraps keyboard focus at both edges", async () => {
    render(AddDialogHarness);
    const dialog = screen.getByRole("dialog");
    const first = screen.getByRole("button", { name: "Close" });
    const last = screen.getByRole("button", { name: /GitHub/ });
    await waitFor(() => expect(screen.getByRole("searchbox")).toHaveFocus());
    last.focus();
    await fireEvent.keyDown(last, { key: "Tab" });
    expect(first).toHaveFocus();
    await fireEvent.keyDown(first, { key: "Tab", shiftKey: true });
    expect(last).toHaveFocus();
    expect(dialog).toContainElement(document.activeElement as HTMLElement);
  });

  it("makes the background inert and restores its prior state on unmount", () => {
    const background = document.createElement("button");
    document.body.append(background);
    const { unmount } = render(AddDialogHarness);
    expect(background.inert).toBe(true);
    unmount();
    expect(Boolean(background.inert)).toBe(false);
    background.remove();
  });

  it("leaves a sibling modal available and gives its Escape priority", async () => {
    const onclose = vi.fn();
    render(AddDialogHarness, { props: { onclose } });
    await waitFor(() => expect(screen.getByRole("searchbox")).toHaveFocus());
    const sibling = document.createElement("div");
    sibling.setAttribute("role", "dialog");
    sibling.setAttribute("aria-modal", "true");
    const input = document.createElement("input");
    sibling.append(input);
    document.body.append(sibling);
    await new Promise(resolve => setTimeout(resolve, 0));
    input.focus();
    expect(input).toHaveFocus();
    expect(Boolean(sibling.inert)).toBe(false);
    await fireEvent.keyDown(input, { key: "Escape" });
    expect(onclose).not.toHaveBeenCalled();
    sibling.remove();
    await new Promise(resolve => setTimeout(resolve, 0));
    await fireEvent.keyDown(window, { key: "Escape" });
    expect(onclose).toHaveBeenCalledOnce();
  });
});


it("starts each chosen task at its heading and returns keyboard focus to search", async () => {
  render(AddDialogHarness);
  const dialog = screen.getByRole("dialog", { name: "Add connection" });
  dialog.scrollTop = 180;
  await fireEvent.click(screen.getByRole("button", { name: /Slack/ }));
  await waitFor(() => expect(dialog.scrollTop).toBe(0));
  expect(screen.getByRole("button", { name: "Back" })).toHaveFocus();
  dialog.scrollTop = 120;
  await fireEvent.click(screen.getByRole("button", { name: "Back" }));
  await waitFor(() => expect(dialog.scrollTop).toBe(0));
  expect(screen.getByRole("searchbox", { name: "Search services" })).toHaveFocus();
});
