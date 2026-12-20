import { fireEvent, render, screen } from "@testing-library/svelte";
import { flushSync } from "svelte";
import { afterEach, describe, expect, it, vi } from "vitest";
import ToastHost from "./ToastHost.svelte";
import { dismissToast, showToast, TOAST_MS } from "../toast.svelte";

describe("ToastHost", () => {
  afterEach(() => {
    dismissToast();
    vi.useRealTimers();
  });

  it("shows a success politely and clears it after four seconds", () => {
    vi.useFakeTimers();
    render(ToastHost);
    showToast("Note restored");
    flushSync();
    expect(screen.getByRole("status")).toHaveTextContent("Note restored");
    vi.advanceTimersByTime(TOAST_MS);
    flushSync();
    expect(screen.getByRole("status")).not.toHaveTextContent("Note restored");
  });

  it("announces an error assertively", () => {
    render(ToastHost);
    showToast("Could not copy", "error");
    flushSync();
    expect(screen.getByRole("alert")).toHaveTextContent("Could not copy");
    expect(screen.getByRole("status")).toBeEmptyDOMElement();
  });

  it("replaces the toast showing instead of stacking, and the newer one keeps its full time", () => {
    vi.useFakeTimers();
    render(ToastHost);
    showToast("First");
    vi.advanceTimersByTime(TOAST_MS - 100);
    showToast("Second");
    flushSync();
    expect(screen.getByRole("status")).toHaveTextContent("Second");
    expect(screen.queryByText("First")).toBeNull();
    vi.advanceTimersByTime(200);
    flushSync();
    expect(screen.getByRole("status")).toHaveTextContent("Second");
  });

  it("can be dismissed", async () => {
    render(ToastHost);
    showToast("Copied");
    flushSync();
    await fireEvent.click(screen.getByRole("button", { name: "Dismiss" }));
    expect(screen.queryByText("Copied")).toBeNull();
  });
});

describe("a toast with an action", () => {
  it("runs the action once and closes", async () => {
    const { showToast, toastState } = await import("../toast.svelte");
    const ToastHost = (await import("./ToastHost.svelte")).default;
    const { render, screen, fireEvent } = await import("@testing-library/svelte");
    const run = vi.fn();
    render(ToastHost);
    showToast("Saved to memory", "success", { label: "Undo", run });
    await fireEvent.click(await screen.findByRole("button", { name: "Undo" }));
    expect(run).toHaveBeenCalledOnce();
    expect(toastState.current).toBeNull();
  });
});
