import { fireEvent, render, screen } from "@testing-library/svelte";
import { expect, it, vi } from "vitest";
import McpDirectory from "./McpDirectory.svelte";

vi.mock("../api", () => ({
  api: {
    mcpDirectory: async () => Array.from({ length: 8 }, (_, i) => ({
      id: String(i), name: `Service ${i}`, description: "Example",
      category: i === 7 ? "Maps" : "Files",
    })),
  },
}));

it("searches the entire connector directory and resets the preview after filtering", async () => {
  render(McpDirectory);
  const show = await screen.findByRole("button", { name: "Show all 8 connectors" });
  expect(screen.queryByText("Service 7")).toBeNull();
  await fireEvent.click(show);
  expect(screen.getByText("Service 7")).toBeVisible();
  const search = screen.getByRole("searchbox");
  await fireEvent.input(search, { target: { value: "Service 7" } });
  expect(screen.getByText("Service 7")).toBeVisible();
  await fireEvent.input(search, { target: { value: "" } });
  expect(screen.queryByText("Service 7")).toBeNull();
  await fireEvent.change(screen.getByLabelText("Category"), { target: { value: "Maps" } });
  expect(screen.getByText("Service 7")).toBeVisible();
});
