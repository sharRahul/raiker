/** Notes follow-up — the full graph screen. */
import { fireEvent, render, screen, within } from "@testing-library/svelte";
import { afterEach, describe, expect, it, vi } from "vitest";
import NotesGraph from "./NotesGraph.svelte";
import { stubFetch } from "../test-helpers";
import { filterGraph, graphLabel, graphViewBox, labelsThatFit, ringLayout } from "../notes";

afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); });

const NODES = [
  { path: "Hub.md", name: "Hub", links_in: 2 },
  { path: "Work/A.md", name: "A", links_in: 0 },
  { path: "B.md", name: "B", links_in: 1 },
  { path: "Lonely.md", name: "Lonely", links_in: 0 },
];
const EDGES = [
  { source: "Work/A.md", target: "Hub.md" },
  { source: "B.md", target: "Hub.md" },
  { source: "Hub.md", target: "B.md" },
];

describe("graph labels", () => {
  it("keeps the end of a long name, where similar names differ", () => {
    expect(graphLabel("Hub")).toBe("Hub");
    expect(graphLabel("Quarterly planning note number 12")).toBe("Quarterly p…number 12");
  });
  it("draws only labels that do not collide, most-linked first", () => {
    const notes = [{ path: "a", name: "First long name" }, { path: "b", name: "Second long name" }, { path: "c", name: "Third" }];
    const placed = { a: { x: 100, y: 100 }, b: { x: 130, y: 104 }, c: { x: 130, y: 160 } };
    expect([...labelsThatFit(notes, placed)]).toEqual(["a", "c"]);
  });
});

describe("filterGraph", () => {
  it("ranks by links, hides unlinked notes unless asked and caps what is drawn", () => {
    const all = filterGraph(NODES, EDGES);
    expect(all.nodes.map((n) => n.name)).toEqual(["Hub", "B", "A"]);
    expect(filterGraph(NODES, EDGES, { orphans: true }).nodes).toHaveLength(4);
    const folder = filterGraph(NODES, EDGES, { filter: "work/" });
    expect(folder.nodes.map((n) => n.name)).toEqual(["A"]);
    expect(folder.edges).toEqual([]);
    const capped = filterGraph(NODES, EDGES, { limit: 2 });
    expect(capped.nodes).toHaveLength(2);
    expect(capped.hidden).toBe(1);
    expect(capped.edges.every((e) => e.source !== "Work/A.md" && e.target !== "Work/A.md")).toBe(true);
  });

  it("places every note, deterministically", () => {
    const paths = Array.from({ length: 40 }, (_, i) => `n${i}.md`);
    const first = ringLayout(paths);
    expect(Object.keys(first)).toHaveLength(40);
    expect(ringLayout(paths)).toEqual(first);
  });
});

describe("graphViewBox", () => {
  it("frames a small graph closely instead of the whole 640 box", () => {
    const [, , w, h] = graphViewBox(ringLayout(["a", "b", "c"])).split(" ").map(Number);
    expect(w).toBe(h);
    expect(w).toBeLessThan(260);
    expect(w).toBeGreaterThanOrEqual(240);
  });

  it("grows with the graph and keeps every note inside", () => {
    const placed = ringLayout(Array.from({ length: 60 }, (_, i) => `n${i}`));
    const [x, y, w] = graphViewBox(placed).split(" ").map(Number);
    for (const p of Object.values(placed)) {
      expect(p.x).toBeGreaterThan(x);
      expect(p.x).toBeLessThan(x + w);
      expect(p.y).toBeGreaterThan(y);
    }
  });
});

describe("NotesGraph", () => {
  it("lists the notebook by links and filters it", async () => {
    stubFetch({ "GET /api/notes/graph": { nodes: NODES, edges: EDGES, unresolved: ["Someday"] } });
    render(NotesGraph);
    const list = await screen.findByRole("list", { name: "Notes by links" });
    expect(within(list).getAllByRole("link").map((a) => a.textContent)).toEqual(["Hub", "B", "A"]);
    expect(screen.getByRole("link", { name: "Someday" })).toBeInTheDocument();
    await fireEvent.click(screen.getByLabelText(/Show notes without links/));
    expect(within(list).getAllByRole("link")).toHaveLength(4);
    await fireEvent.input(screen.getByLabelText("Filter notes"), { target: { value: "zzz" } });
    expect(await screen.findByText("No note matches that filter.")).toBeInTheDocument();
  });

  it("keeps the drawn links reachable and named", async () => {
    stubFetch({ "GET /api/notes/graph": { nodes: NODES, edges: EDGES, unresolved: [] } });
    render(NotesGraph);
    const graph = await screen.findByRole("group", { name: /^Note graph: 3 notes/ });
    expect(screen.queryByRole("img", { name: /notes and/ })).toBeNull();
    expect(within(graph).getByRole("link", { name: /^Hub, \d+ links$/ })).toBeInTheDocument();
  });

  it("says when the graph cannot be read", async () => {
    stubFetch({ "GET /api/notes/graph": { __status: 500, detail: { reason_code: "boom" } } });
    render(NotesGraph);
    expect(await screen.findByRole("alert")).toHaveTextContent("The notebook graph could not be read");
  });
});
