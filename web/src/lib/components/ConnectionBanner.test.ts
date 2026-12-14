import { fireEvent, render, screen } from "@testing-library/svelte";
import { afterEach, expect, it, vi } from "vitest";
import ConnectionBanner from "./ConnectionBanner.svelte";

afterEach(() => vi.useRealTimers());

it("says Raiker stopped answering after two misses, then that it is back (2026-12-14)", async () => {
  vi.useFakeTimers();
  let up = false;
  const probe = vi.fn(async () => { if (!up) throw new Error("Failed to fetch"); return {}; });
  render(ConnectionBanner, { intervalMs: 1000, probe });

  await vi.advanceTimersByTimeAsync(1000);
  expect(screen.queryByTestId("connection-banner")).not.toBeInTheDocument();
  await vi.advanceTimersByTimeAsync(1000);
  const banner = screen.getByRole("alert");
  expect(banner).toHaveTextContent(/Raiker stopped answering/);
  expect(screen.getByRole("button", { name: "Try now" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Copy details" })).toBeInTheDocument();
  await fireEvent.click(screen.getByRole("button", { name: "How to fix" }));
  expect(screen.getByRole("button", { name: "Copy: raiker-app" })).toBeInTheDocument();

  up = true;
  await vi.advanceTimersByTimeAsync(1000);
  expect(screen.getByRole("status")).toHaveTextContent(/Raiker is back/);
  await vi.advanceTimersByTimeAsync(4000);
  expect(screen.queryByTestId("connection-banner")).not.toBeInTheDocument();
});

it("does not cry outage over one dropped request", async () => {
  vi.useFakeTimers();
  let calls = 0;
  const probe = vi.fn(async () => { calls += 1; if (calls === 1) throw new Error("blip"); return {}; });
  render(ConnectionBanner, { intervalMs: 1000, probe });
  await vi.advanceTimersByTimeAsync(3000);
  expect(screen.queryByTestId("connection-banner")).not.toBeInTheDocument();
});
