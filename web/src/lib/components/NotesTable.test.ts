/** Notes follow-up — Bases-style property views. */
import { fireEvent, render, screen, within } from "@testing-library/svelte";
import { afterEach, describe, expect, it, vi } from "vitest";
import NotesTable from "./NotesTable.svelte";
import { stubFetch } from "../test-helpers";
import { propertyView } from "../notes";

afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); });

const ROWS = [
  { path: "Dune.md", name: "Dune", mtime: 3, tags: [], properties: { status: "reading", rating: 5 } },
  { path: "Emma.md", name: "Emma", mtime: 1, tags: [], properties: { status: "done", rating: 10 } },
  { path: "Ideas.md", name: "Ideas", mtime: 2, tags: [], properties: {} },
];

describe("propertyView", () => {
  it("filters by a property and value, and sorts numbers as numbers with missing values last", () => {
    expect(propertyView(ROWS, { filterKey: "status" }).map((r) => r.name)).toEqual(["Dune", "Emma"]);
    expect(propertyView(ROWS, { filterKey: "status", filterValue: "DON" }).map((r) => r.name)).toEqual(["Emma"]);
    expect(propertyView(ROWS, { sortKey: "rating" }).map((r) => r.name)).toEqual(["Dune", "Emma", "Ideas"]);
    expect(propertyView(ROWS, { sortKey: "rating", descending: true }).map((r) => r.name)).toEqual(["Emma", "Dune", "Ideas"]);
    expect(propertyView(ROWS, { sortKey: "modified" }).map((r) => r.name)).toEqual(["Emma", "Ideas", "Dune"]);
  });
});

describe("NotesTable", () => {
  it("shows notes with their properties, filters and sorts by a column", async () => {
    stubFetch({ "GET /api/notes/properties": { keys: ["rating", "status"], rows: ROWS } });
    render(NotesTable);
    const table = await screen.findByRole("table");
    const names = () => within(table).getAllByRole("link").map((a) => a.textContent);
    expect(names()).toEqual(["Dune", "Emma", "Ideas"]);
    await fireEvent.click(within(table).getByRole("button", { name: "rating" }));
    await fireEvent.click(within(table).getByRole("button", { name: "rating" }));
    expect(names()).toEqual(["Emma", "Dune", "Ideas"]);
    await fireEvent.change(screen.getByLabelText("Filter property"), { target: { value: "status" } });
    await fireEvent.input(screen.getByLabelText("Filter value"), { target: { value: "read" } });
    expect(names()).toEqual(["Dune"]);
    expect(screen.getByText("1 of 3 notes")).toBeInTheDocument();
  });

  it("explains front matter when no note has properties", async () => {
    stubFetch({ "GET /api/notes/properties": { keys: [], rows: [] } });
    render(NotesTable);
    expect(await screen.findByText(/No note has properties yet/)).toBeInTheDocument();
  });
});
