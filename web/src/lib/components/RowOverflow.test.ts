import { fireEvent, render, screen, waitFor } from "@testing-library/svelte";
import { expect, it, vi } from "vitest";
import RowOverflow from "./RowOverflow.svelte";

it("Escape closes the open menu without reaching an enclosing dialog", async () => {
  const parentEscape = vi.fn();
  window.addEventListener("keydown", parentEscape);
  try {
    render(RowOverflow, { label: "Ollama", items: [{ label: "Test connection", run: vi.fn() }] });
    const trigger = screen.getByRole("button", { name: "More actions for Ollama" });
    await fireEvent.click(trigger);
    expect(screen.getByRole("menu")).toBeVisible();
    await fireEvent.keyDown(window, { key: "Escape" });
    expect(screen.queryByRole("menu")).toBeNull();
    expect(trigger).toHaveFocus();
    expect(parentEscape).not.toHaveBeenCalled();
  } finally {
    window.removeEventListener("keydown", parentEscape);
  }
});

it("opening focuses the first item and the arrows, Home and End move between items", async () => {
  render(RowOverflow, {
    label: "Audit project",
    items: [
      { label: "Archive", run: vi.fn() },
      { label: "Move…", run: vi.fn(), disabled: true },
      { label: "Delete…", run: vi.fn() },
    ],
  });
  await fireEvent.click(screen.getByRole("button", { name: "More actions for Audit project" }));
  const menu = screen.getByRole("menu");
  const archive = screen.getByRole("menuitem", { name: "Archive" });
  const remove = screen.getByRole("menuitem", { name: "Delete…" });
  await waitFor(() => expect(archive).toHaveFocus());
  await fireEvent.keyDown(menu, { key: "ArrowDown" });
  expect(remove).toHaveFocus();
  await fireEvent.keyDown(menu, { key: "ArrowDown" });
  expect(archive).toHaveFocus();
  await fireEvent.keyDown(menu, { key: "ArrowUp" });
  expect(remove).toHaveFocus();
  await fireEvent.keyDown(menu, { key: "Home" });
  expect(archive).toHaveFocus();
  await fireEvent.keyDown(menu, { key: "End" });
  expect(remove).toHaveFocus();
  await fireEvent.keyDown(menu, { key: "Tab" });
  expect(screen.queryByRole("menu")).toBeNull();
});

it("choosing an item returns focus to the trigger before the action runs", async () => {
  let focusedDuringRun: Element | null = null;
  render(RowOverflow, {
    label: "Audit project",
    items: [{ label: "Move…", run: () => { focusedDuringRun = document.activeElement; } }],
  });
  const trigger = screen.getByRole("button", { name: "More actions for Audit project" });
  await fireEvent.click(trigger);
  await fireEvent.click(screen.getByRole("menuitem", { name: "Move…" }));
  expect(focusedDuringRun).toBe(trigger);
  expect(screen.queryByRole("menu")).toBeNull();
});

it("a scroll closes the menu only when its row has moved", async () => {
  render(RowOverflow, { label: "Ollama", items: [{ label: "Details", run: vi.fn() }] });
  const trigger = screen.getByRole("button", { name: "More actions for Ollama" });
  await fireEvent.click(trigger);
  // The late report of a scroll that ended before the menu opened.
  await fireEvent.scroll(window);
  expect(screen.getByRole("menu")).toBeInTheDocument();
  vi.spyOn(trigger, "getBoundingClientRect").mockReturnValue(new DOMRect(0, -40, 24, 24));
  await fireEvent.scroll(window);
  expect(screen.queryByRole("menu")).toBeNull();
});

it("with room on neither side the menu stays below the top bar and inside the window", async () => {
  const bar = document.createElement("header");
  bar.className = "topbar";
  bar.getBoundingClientRect = () => new DOMRect(0, 0, 750, 56);
  const main = document.createElement("main");
  document.body.append(bar, main);
  const height = vi.spyOn(HTMLElement.prototype, "offsetHeight", "get").mockReturnValue(144);
  vi.stubGlobal("innerHeight", 330);
  try {
    render(RowOverflow, { target: main, props: { label: "Stats", items: [{ label: "Archive", run: vi.fn() }] } });
    const trigger = screen.getByRole("button", { name: "More actions for Stats" });
    vi.spyOn(trigger, "getBoundingClientRect").mockReturnValue(new DOMRect(660, 175, 44, 44));
    await fireEvent.click(trigger);
    await waitFor(() => expect(screen.getByRole("menu").style.top).toBe("178px"));
  } finally {
    height.mockRestore();
    vi.unstubAllGlobals();
    bar.remove();
    main.remove();
  }
});
