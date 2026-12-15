/** LazyRoute — a slow first load says the page is coming; a fast one stays silent. */
import { render, screen } from "@testing-library/svelte";
import { afterEach, describe, expect, it, vi } from "vitest";

const pending: { resolve: (c: unknown) => void } = { resolve: () => {} };
vi.mock("../routeComponents", () => ({
  peekRoute: () => null,
  loadRoute: () => new Promise((resolve) => { pending.resolve = resolve; }),
}));

import LazyRoute from "./LazyRoute.svelte";

afterEach(() => { vi.useRealTimers(); });

describe("LazyRoute", () => {
  it("shows nothing for a fast load, then a quiet status once the wait is slow", async () => {
    vi.useFakeTimers();
    render(LazyRoute, { route: "extensions" });
    await vi.advanceTimersByTimeAsync(300);
    expect(screen.queryByRole("status")).toBeNull();
    await vi.advanceTimersByTimeAsync(200);
    expect(screen.getByRole("status")).toHaveTextContent("Opening this page…");
  });
});
