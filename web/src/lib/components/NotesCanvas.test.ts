import { fireEvent, render, screen, waitFor } from "@testing-library/svelte";
import { afterEach, describe, expect, it, vi } from "vitest";
import NotesCanvas from "./NotesCanvas.svelte";
import { api } from "../api";
import { stubFetch } from "../test-helpers";
import {
  addNoteCard, addTextCard, canvasFrame, safeCanvasUrl, connectNodes, moveNode, removeNode, type CanvasDoc,
} from "../notes";

const BOARD = {
  path: "Plan.canvas", name: "Plan", mtime: 10,
  document: {
    nodes: [
      { id: "a", type: "text", text: "Start here", x: 0, y: 0, width: 200, height: 80 },
      { id: "b", type: "file", file: "Projects/Raiker.md", x: 300, y: 0, width: 240, height: 120 },
    ],
    edges: [{ id: "e", fromNode: "a", toNode: "b" }],
    "x-other": { kept: true },
  },
};

afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); vi.useRealTimers(); });

describe("canvas helpers", () => {
  const empty: CanvasDoc = { nodes: [], edges: [] };

  it("adds cards beside the last one, snapped to the grid", () => {
    const [one, first] = addTextCard(empty, "hi");
    const [two] = addNoteCard(one, "Ideas.md");
    expect(one.nodes[0]).toMatchObject({ id: first, type: "text", x: 0, y: 0 });
    expect(two.nodes[1]).toMatchObject({ type: "file", file: "Ideas.md", x: 280, y: 0 });
    expect(moveNode(two, first, 33, 47).nodes[0]).toMatchObject({ x: 40, y: 40 });
  });

  it("connects once and removes a card with its connections", () => {
    const doc = BOARD.document as unknown as CanvasDoc;
    expect(connectNodes(doc, "b", "a").edges).toHaveLength(1);
    expect(connectNodes(doc, "a", "a")).toBe(doc);
    const removed = removeNode(doc, "a");
    expect(removed.nodes.map((n) => n.id)).toEqual(["b"]);
    expect(removed.edges).toEqual([]);
    expect(removed["x-other"]).toEqual({ kept: true });
  });

  it("links only http(s) and mailto addresses", () => {
    expect(safeCanvasUrl("https://jsoncanvas.org/")).toBe("https://jsoncanvas.org/");
    expect(safeCanvasUrl("mailto:a@example.com")).toBe("mailto:a@example.com");
    expect(safeCanvasUrl("javascript:alert(1)")).toBeNull();
    expect(safeCanvasUrl("data:text/html,x")).toBeNull();
    expect(safeCanvasUrl("not a url")).toBeNull();
    expect(safeCanvasUrl(undefined)).toBeNull();
  });

  it("frames negative positions into view", () => {
    const frame = canvasFrame({ nodes: [{ id: "n", type: "text", x: -100, y: -60, width: 50, height: 50 }], edges: [] });
    expect(frame.left).toBe(-140);
    expect(frame.top).toBe(-100);
  });
});

describe("NotesCanvas", () => {
  it("opens the first board with its cards and note link", async () => {
    stubFetch({ "GET /api/notes/canvases": { canvases: [{ path: "Plan.canvas", name: "Plan", mtime: 10 }] }, "GET /api/notes/canvas": BOARD });
    render(NotesCanvas, { notes: [{ path: "Ideas.md", name: "Ideas" }] });
    expect(await screen.findByRole("group", { name: /^Card: Start here/ })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Raiker" })).toHaveAttribute("href", "#/notes?note=Projects%2FRaiker.md");
  });

  it("saves a moved card against the version it read, keeping other fields", async () => {
    const fetchMock = stubFetch({
      "GET /api/notes/canvases": { canvases: [{ path: "Plan.canvas", name: "Plan", mtime: 10 }] },
      "GET /api/notes/canvas": BOARD,
      "PUT /api/notes/canvas": { ...BOARD, mtime: 11 },
    });
    render(NotesCanvas, {});
    const card = await screen.findByRole("group", { name: /^Card: Start here/ });
    // A card holds a link or its text box, so it is not a button.
    expect(screen.queryByRole("button", { name: /^Card: / })).toBeNull();
    await fireEvent.keyDown(card, { key: "ArrowRight" });
    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("Saved"), { timeout: 2000 });
    const put = fetchMock.mock.calls.find(([, init]) => (init as RequestInit)?.method === "PUT");
    const body = JSON.parse(String((put?.[1] as RequestInit).body));
    expect(body.expected_mtime).toBe(10);
    expect(body.document.nodes[0].x).toBe(20);
    expect(body.document["x-other"]).toEqual({ kept: true });
  });

  it("lets go of a card when the drag is cancelled", async () => {
    stubFetch({
      "GET /api/notes/canvases": { canvases: [{ path: "Plan.canvas", name: "Plan", mtime: 10 }] },
      "GET /api/notes/canvas": BOARD,
      "PUT /api/notes/canvas": { ...BOARD, mtime: 11 },
    });
    render(NotesCanvas, {});
    const card = await screen.findByRole("group", { name: /^Card: Start here/ });
    const at = (type: string, x: number) =>
      Object.assign(new MouseEvent(type, { bubbles: true, cancelable: true, button: 0, clientX: x, clientY: 0 }), { pointerId: 1 });
    await fireEvent(card, at("pointerdown", 0));
    await fireEvent(card, at("pointermove", 40));
    const held = card.getAttribute("style");
    await fireEvent(card, at("pointercancel", 40));
    await fireEvent(card, at("pointermove", 400));
    expect(card.getAttribute("style")).toBe(held);
  });

  it("shows an unsafe link card as text, not a link", async () => {
    const board = { ...BOARD, document: { nodes: [{ id: "l", type: "link", url: "javascript:alert(1)", x: 0, y: 0, width: 200, height: 80 }], edges: [] } };
    stubFetch({ "GET /api/notes/canvases": { canvases: [{ path: "Plan.canvas", name: "Plan", mtime: 10 }] }, "GET /api/notes/canvas": board });
    render(NotesCanvas, {});
    expect(await screen.findByText("javascript:alert(1)")).toBeInTheDocument();
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
  });

  it("saves edits in order before switching boards", async () => {
    const other = { ...BOARD, path: "Other.canvas", name: "Other" };
    stubFetch({
      "GET /api/notes/canvases": { canvases: [BOARD, other] },
      "GET /api/notes/canvas?path=Plan.canvas": BOARD,
      "GET /api/notes/canvas?path=Other.canvas": other,
    });
    const firstSave = Promise.withResolvers<typeof BOARD>();
    const save = vi.spyOn(api.notes, "saveCanvas")
      .mockReturnValueOnce(firstSave.promise)
      .mockResolvedValueOnce({ ...BOARD, mtime: 12 });
    render(NotesCanvas, {});
    const card = await screen.findByRole("group", { name: /^Card: Start here/ });
    await fireEvent.keyDown(card, { key: "ArrowRight" });
    await waitFor(() => expect(save).toHaveBeenCalledTimes(1), { timeout: 2000 });
    await fireEvent.keyDown(card, { key: "ArrowRight" });
    await fireEvent.change(screen.getByRole("combobox", { name: "Board" }), { target: { value: other.path } });
    expect(save).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("combobox", { name: "Board" })).toHaveValue(BOARD.path);
    firstSave.resolve({ ...BOARD, mtime: 11 });
    await screen.findByRole("group", { name: "Board Other.canvas" });
    expect(save).toHaveBeenNthCalledWith(2, BOARD.path, expect.objectContaining({
      nodes: expect.arrayContaining([expect.objectContaining({ id: "a", x: 40 })]),
    }), 11);
  });

  it("says when there are no boards", async () => {
    stubFetch({ "GET /api/notes/canvases": { canvases: [] } });
    render(NotesCanvas, {});
    expect(await screen.findByText(/No boards yet/)).toBeInTheDocument();
  });
});
