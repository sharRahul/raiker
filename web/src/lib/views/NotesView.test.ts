import { fireEvent, render, screen, waitFor, within } from "@testing-library/svelte";
import { afterEach, describe, expect, it, vi } from "vitest";
import NotesView from "./NotesView.svelte";
import { stubFetch } from "../test-helpers";
import { api } from "../api";
import { mayLeave } from "../leaveGuard";

const draftKey = (path: string) => `raiker.notes.draft:${location.pathname}::${path}`;

const note = {
  path: "Alpha.md", name: "Alpha", content: "# Alpha\n\nSee [[Beta]] #idea", mtime: 1,
  properties: { status: "draft" }, tags: ["idea"], aliases: [],
  headings: [{ level: 1, text: "Alpha", line: 0 }], tasks: [], links: [], links_updated: 0,
};
function routes(extra: Record<string, unknown> = {}) {
  return stubFetch({
    "GET /api/notes": { root: "/workspace/Notes", notes: [
      { path: "Alpha.md", name: "Alpha", mtime: 1, size: 20 },
      { path: "Beta.md", name: "Beta", mtime: 1, size: 20 },
    ], tags: [{ tag: "idea", count: 1 }] },
    "GET /api/notes/note": note,
    "GET /api/notes/backlinks": { path: "Alpha.md", linked: [], unlinked: [] },
    "GET /api/notes/graph": { nodes: [], edges: [], unresolved: [] },
    "GET /api/notes/properties": { keys: [], rows: [] }, "GET /api/notes/canvases": { canvases: [] }, ...extra,
  });
}
afterEach(() => { sessionStorage.clear(); vi.unstubAllGlobals(); vi.restoreAllMocks(); window.history.replaceState(null, "", "#/notes"); });

describe("Notes", () => {
  it("selects another wiki link by keyboard and places the caret after the link", async () => {
    routes();
    navigate("Alpha.md");
    render(NotesView);
    await fireEvent.click(await screen.findByRole("button", { name: "Edit" }));
    const editor = screen.getByRole<HTMLTextAreaElement>("textbox", { name: "Note text" });
    await fireEvent.input(editor, { target: { value: "See [[" } });
    expect(await screen.findByRole("option", { name: "Beta" })).toHaveAttribute("aria-selected", "true");
    await fireEvent.keyDown(editor, { key: "ArrowDown", isComposing: true });
    expect(screen.getByRole("option", { name: "Beta" })).toHaveAttribute("aria-selected", "true");
    await fireEvent.keyDown(editor, { key: "ArrowDown" });
    expect(screen.getByRole("option", { name: "Alpha" })).toHaveAttribute("aria-selected", "true");
    await fireEvent.keyDown(editor, { key: "Enter" });
    expect(editor).toHaveValue("See [[Alpha]]");
    expect(editor.selectionStart).toBe("See [[Alpha]]".length);
    expect(editor).toHaveFocus();
  });

  it("keeps the query on failure and distinguishes retry with no matches", async () => {
    routes();
    vi.spyOn(api.notes, "search").mockRejectedValueOnce(new Error("offline")).mockResolvedValueOnce([]);
    render(NotesView);
    const field = screen.getByRole("searchbox");
    await fireEvent.input(field, { target: { value: "planning" } });
    await fireEvent.submit(field.closest("form")!);
    expect(await screen.findByRole("alert")).toHaveTextContent("Note search is unavailable");
    expect(field).toHaveValue("planning");
    await fireEvent.click(screen.getByRole("button", { name: "Retry search" }));
    expect(await screen.findByText("No matching notes")).toBeInTheDocument();
  });
  it("has one note region instead of nesting another main landmark", async () => {
    routes(); render(NotesView);
    expect(await screen.findByRole("region", { name: "Note content" })).toBeInTheDocument();
    expect(screen.queryByRole("main")).toBeNull();
  });

  it("waits for a pending note save before allowing navigation", async () => {
    routes();
    let resolve!: (value: typeof note) => void;
    vi.spyOn(api.notes, "save").mockImplementation(() => new Promise(yes => { resolve = yes; }));
    navigate("Alpha.md"); render(NotesView);
    await screen.findByRole("button", { name: "Alpha" });
    await fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    await fireEvent.input(screen.getByRole("textbox", { name: "Note text" }), { target: { value: "Keep this" } });
    let allowed = false;
    const answer = Promise.resolve(mayLeave("#/home")).then(result => { allowed = result; });
    await waitFor(() => expect(resolve).toBeTypeOf("function"));
    expect(allowed).toBe(false);
    expect(screen.getByRole("status")).toHaveTextContent("Saving");
    const unload = new Event("beforeunload", { cancelable: true });
    window.dispatchEvent(unload);
    expect(unload.defaultPrevented).toBe(true);
    resolve({ ...note, content: "Keep this", mtime: 2 });
    await answer;
    expect(allowed).toBe(true);
  });

  it("keeps the owner in Notes with their text if the exit save fails", async () => {
    routes({ "PUT /api/notes/note": { __status: 503 } });
    navigate("Alpha.md"); render(NotesView);
    await screen.findByRole("button", { name: "Alpha" });
    await fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    const editor = screen.getByRole("textbox", { name: "Note text" });
    await fireEvent.input(editor, { target: { value: "Keep this draft" } });
    await expect(mayLeave("#/home")).resolves.toBe(false);
    expect(editor).toHaveValue("Keep this draft");
    expect(screen.getByRole("button", { name: "Save note" })).toBeEnabled();
  });
  function navigate(path: string) {
    window.history.replaceState(null, "", "#/notes?note=" + path);
    window.dispatchEvent(new HashChangeEvent("hashchange"));
  }

  it.each(["success", "failure"])("ignores a late note-read %s after selecting another note", async (outcome) => {
    routes();
    let resolve!: (value: typeof note) => void;
    let reject!: (reason: unknown) => void;
    const late = new Promise<typeof note>((yes, no) => { resolve = yes; reject = no; });
    const read = vi.spyOn(api.notes, "read").mockImplementation(path => path === "Alpha.md" ? late : Promise.resolve({ ...note, path, name: "Beta", content: "# Beta" }));
    navigate("Alpha.md"); render(NotesView);
    await waitFor(() => expect(read).toHaveBeenCalledWith("Alpha.md"));
    navigate("Beta.md");
    await screen.findByRole("button", { name: "Beta" });
    if (outcome === "success") resolve(note); else reject(new Error("Old read failed"));
    await new Promise(resolve => setTimeout(resolve, 0));
    expect(screen.getByRole("button", { name: "Beta" })).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("keeps backlinks owned by the selected note", async () => {
    routes();
    let resolve!: (value: Awaited<ReturnType<typeof api.notes.backlinks>>) => void;
    const late = new Promise<Awaited<ReturnType<typeof api.notes.backlinks>>>(yes => { resolve = yes; });
    vi.spyOn(api.notes, "read").mockImplementation(path => Promise.resolve({ ...note, path, name: path.replace(".md", "") }));
    const links = vi.spyOn(api.notes, "backlinks").mockImplementation(path => path === "Alpha.md" ? late : Promise.resolve({ path, linked: [], unlinked: [] }));
    navigate("Alpha.md"); render(NotesView);
    await waitFor(() => expect(links).toHaveBeenCalledWith("Alpha.md"));
    navigate("Beta.md");
    await screen.findByRole("button", { name: "Beta" });
    resolve({ path: "Alpha.md", linked: [{ path: "Old.md", name: "Wrong old backlink", line: 1, context: "Old", match: "Alpha" }], unlinked: [] });
    await new Promise(resolve => setTimeout(resolve, 0));
    expect(screen.queryByText("Wrong old backlink")).toBeNull();
  });

  it("does not restore old search results after clearing the search", async () => {
    routes();
    let resolve!: (value: Awaited<ReturnType<typeof api.notes.search>>) => void;
    const search = vi.spyOn(api.notes, "search").mockImplementation(() => new Promise(yes => { resolve = yes; }));
    render(NotesView);
    const field = screen.getByRole("searchbox");
    await fireEvent.input(field, { target: { value: "old" } });
    await fireEvent.submit(field.closest("form")!);
    await waitFor(() => expect(search).toHaveBeenCalledWith("old"));
    await fireEvent.input(field, { target: { value: "" } });
    resolve([{ path: "Old.md", name: "Old result", snippet: "obsolete", line: 1, mtime: 1 }]);
    await new Promise(resolve => setTimeout(resolve, 0));
    expect(screen.queryByText("Old result")).toBeNull();
  });

  it("serializes saves and preserves edits made while the first save is pending", async () => {
    routes();
    let resolve!: (value: typeof note) => void;
    const save = vi.spyOn(api.notes, "save")
      .mockImplementationOnce(() => new Promise(yes => { resolve = yes; }))
      .mockImplementation((path, content) => Promise.resolve({ ...note, path, content, mtime: 3 }));
    navigate("Alpha.md"); render(NotesView);
    await screen.findByRole("button", { name: "Alpha" });
    await fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    const editor = screen.getByRole("textbox", { name: "Note text" });
    await fireEvent.input(editor, { target: { value: "First edit" } });
    await fireEvent.keyDown(editor, { key: "s", ctrlKey: true });
    await waitFor(() => expect(save).toHaveBeenCalledTimes(1));
    await fireEvent.input(editor, { target: { value: "Newer edit" } });
    await fireEvent.keyDown(editor, { key: "s", ctrlKey: true });
    expect(save).toHaveBeenCalledTimes(1);
    resolve({ ...note, content: "First edit", mtime: 2 });
    await waitFor(() => expect(save).toHaveBeenCalledTimes(2));
    expect(save).toHaveBeenLastCalledWith("Alpha.md", "Newer edit", 2);
    expect(editor).toHaveValue("Newer edit");
    expect(await screen.findByText("Saved", { selector: ".status" })).toBeInTheDocument();
  });
  it("saves edits typed during a note switch before opening the other note", async () => {
    const beta = { ...note, path: "Beta.md", name: "Beta", content: "Other note" };
    routes({ "GET /api/notes/note?path=Beta.md": beta });
    const first = Promise.withResolvers<typeof note>();
    const save = vi.spyOn(api.notes, "save")
      .mockReturnValueOnce(first.promise)
      .mockResolvedValueOnce({ ...note, content: "Latest edit", mtime: 3 });
    navigate("Alpha.md"); render(NotesView);
    await fireEvent.click(await screen.findByRole("button", { name: "Edit" }));
    const editor = screen.getByRole("textbox", { name: "Note text" });
    await fireEvent.input(editor, { target: { value: "First edit" } });
    navigate("Beta.md");
    await waitFor(() => expect(save).toHaveBeenCalledTimes(1));
    await fireEvent.input(editor, { target: { value: "Latest edit" } });
    first.resolve({ ...note, content: "First edit", mtime: 2 });
    await screen.findByDisplayValue("Other note");
    expect(save).toHaveBeenNthCalledWith(2, "Alpha.md", "Latest edit", 2);
  });

  it("keeps unsaved text for this tab and restores it after a reload", async () => {
    routes();
    vi.spyOn(api.notes, "save").mockImplementation(() => new Promise(() => {}));
    navigate("Alpha.md");
    const first = render(NotesView);
    await fireEvent.click(await screen.findByRole("button", { name: "Edit" }));
    await fireEvent.input(screen.getByRole("textbox", { name: "Note text" }), { target: { value: "typed before reload" } });
    expect(JSON.parse(sessionStorage.getItem(draftKey("Alpha.md")) ?? "{}")).toEqual({ content: "typed before reload", mtime: 1 });
    expect(localStorage.getItem(draftKey("Alpha.md"))).toBeNull();
    first.unmount();

    render(NotesView);
    expect(await screen.findByText("Restored edits that were not saved before the page reloaded.")).toBeInTheDocument();
    await fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    expect(screen.getByRole("textbox", { name: "Note text" })).toHaveValue("typed before reload");
  });

  it("keeps edits made against an older version aside, without touching the newer note", async () => {
    routes();
    sessionStorage.setItem(draftKey("Alpha.md"), JSON.stringify({ content: "stale edit", mtime: 0 }));
    navigate("Alpha.md");
    const first = render(NotesView);
    const notice = await screen.findByTestId("stale-draft");
    expect(notice).toHaveTextContent(/older version of this note/);
    expect(notice).toHaveTextContent("stale edit");
    // Still there after another reload, until the owner decides.
    first.unmount();
    render(NotesView);
    await fireEvent.click(await screen.findByRole("button", { name: "Use my edits" }));
    expect(screen.queryByTestId("stale-draft")).toBeNull();
    await fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    expect(screen.getByRole("textbox", { name: "Note text" })).toHaveValue("stale edit");
  });

  it("discards older edits only when asked", async () => {
    routes();
    sessionStorage.setItem(draftKey("Alpha.md"), JSON.stringify({ content: "stale edit", mtime: 0 }));
    navigate("Alpha.md");
    render(NotesView);
    await fireEvent.click(await screen.findByRole("button", { name: "Discard them" }));
    expect(screen.queryByTestId("stale-draft")).toBeNull();
    expect(sessionStorage.getItem(`raiker.notes.stale-draft:${location.pathname}::Alpha.md`)).toBeNull();
  });

  it("keeps the editor read-only while a rename is in flight", async () => {
    routes();
    navigate("Alpha.md");
    let finish: (value: unknown) => void = () => {};
    vi.spyOn(api.notes, "rename").mockReturnValue(new Promise((resolve) => { finish = resolve; }) as never);
    render(NotesView);
    await fireEvent.click(await screen.findByRole("button", { name: "Edit" }));
    const editor = screen.getByRole<HTMLTextAreaElement>("textbox", { name: "Note text" });
    await fireEvent.click(screen.getByTitle("Rename"));
    await fireEvent.input(screen.getByRole("textbox", { name: "New name" }), { target: { value: "Gamma" } });
    await fireEvent.click(screen.getByRole("button", { name: "Rename" }));
    await waitFor(() => expect(editor).toHaveAttribute("readonly"));
    expect(screen.getByRole("button", { name: "Move to trash" })).toBeDisabled();
    finish({ ...note, path: "Gamma.md", name: "Gamma", links_updated: 0, links_failed: [] });
    await waitFor(() => expect(screen.getByRole("button", { name: "Move to trash" })).toBeEnabled());
  });

  it("offers to update the links a rename could not rewrite, and clears once they are", async () => {
    routes();
    navigate("Alpha.md");
    const renamed = { ...note, path: "Gamma.md", name: "Gamma", links_updated: 0, links_failed: ["Beta.md"] };
    vi.spyOn(api.notes, "rename").mockResolvedValue(renamed);
    const read = api.notes.read.bind(api.notes);
    vi.spyOn(api.notes, "read").mockImplementation((path: string) => (path === "Gamma.md" ? Promise.resolve(renamed) : read(path)));
    const relink = vi.spyOn(api.notes, "relink").mockResolvedValue({ ...renamed, links_updated: 1, links_failed: [] });
    render(NotesView);
    await fireEvent.click(await screen.findByTitle("Rename"));
    await fireEvent.input(screen.getByRole("textbox", { name: "New name" }), { target: { value: "Gamma" } });
    await fireEvent.click(screen.getByRole("button", { name: "Rename" }));
    const pending = await screen.findByTestId("relink-pending");
    expect(pending).toHaveTextContent("1 note still links to the old name: Beta.md");
    await fireEvent.click(within(pending).getByRole("button", { name: "Update links" }));
    expect(relink).toHaveBeenCalledWith("Alpha.md", "Gamma.md", ["Beta.md"]);
    await waitFor(() => expect(screen.queryByTestId("relink-pending")).toBeNull());
  });

  it("offers Undo after moving a note to the trash and reopens it", async () => {
    routes();
    vi.stubGlobal("confirm", () => true);
    const trash = vi.spyOn(api.notes, "trash").mockResolvedValue({ ok: true, trashed: ".trash/Alpha.md" });
    const restore = vi.spyOn(api.notes, "restore").mockResolvedValue({ ok: true, path: "Alpha.md" });
    navigate("Alpha.md");
    render(NotesView);
    await fireEvent.click(await screen.findByRole("button", { name: "Move to trash" }));
    await waitFor(() => expect(trash).toHaveBeenCalledWith("Alpha.md"));
    expect(await screen.findByText(/Moved “Alpha.md” to the trash/)).toBeInTheDocument();
    await fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    await waitFor(() => expect(restore).toHaveBeenCalledWith(".trash/Alpha.md", "Alpha.md"));
    await waitFor(() => expect(window.location.hash).toContain("Alpha"));
    // The restored note opens again, not just its address.
    expect(await screen.findByRole("button", { name: "Edit" })).toBeInTheDocument();
  });

  it("keeps Undo with an explanation when the trashed note cannot be put back", async () => {
    routes();
    vi.stubGlobal("confirm", () => true);
    vi.spyOn(api.notes, "trash").mockResolvedValue({ ok: true, trashed: ".trash/Alpha.md" });
    vi.spyOn(api.notes, "restore").mockRejectedValue(new Error("note_exists"));
    navigate("Alpha.md");
    render(NotesView);
    await fireEvent.click(await screen.findByRole("button", { name: "Move to trash" }));
    await fireEvent.click(await screen.findByRole("button", { name: "Undo" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("The note was not put back");
    expect(screen.getByRole("button", { name: "Undo" })).toBeEnabled();
  });

  it("opens a note with Markdown, properties and link navigation", async () => {
    routes(); window.history.replaceState(null, "", "#/notes?note=Alpha.md");
    render(NotesView);
    expect(await screen.findByRole("button", { name: "Alpha" })).toBeInTheDocument();
    expect(screen.getByRole("definition")).toHaveTextContent("draft");
    expect(within(screen.getByRole("article")).getByRole("link", { name: "Beta" })).toHaveAttribute("href", "#/notes?note=Beta");
    expect(within(screen.getByRole("article")).getByRole("link", { name: "#idea" })).toHaveAttribute("href", "#/notes?search=tag%3Aidea");
    await fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    expect(screen.getByRole("textbox", { name: "Note text" })).toHaveValue(note.content);
  });

  it("saves with the opened version and keeps the newer draft after a save failure", async () => {
    const fetch = routes({ "PUT /api/notes/note": { __status: 409, detail: { reason_code: "note_changed_elsewhere" } } });
    window.history.replaceState(null, "", "#/notes?note=Alpha.md"); render(NotesView);
    await screen.findByRole("button", { name: "Alpha" });
    await fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    const editor = screen.getByRole("textbox", { name: "Note text" });
    await fireEvent.input(editor, { target: { value: "My unsaved draft" } });
    await fireEvent.keyDown(editor, { key: "s", ctrlKey: true });
    expect(await screen.findByRole("alert")).toHaveTextContent("changed somewhere else");
    expect(fetch).toHaveBeenCalledWith("/api/notes/note", expect.objectContaining({
      method: "PUT", body: JSON.stringify({ path: "Alpha.md", content: "My unsaved draft", expected_mtime: 1 }),
    }));
    window.location.hash = "#/notes?note=Beta.md";
    window.dispatchEvent(new HashChangeEvent("hashchange"));
    await waitFor(() => expect(window.location.hash).toBe("#/notes?note=Alpha.md"));
    expect(editor).toHaveValue("My unsaved draft");
    expect(screen.getByRole("alert")).toHaveTextContent("changed somewhere else");
  });

  it("reports an unreadable folder without an invented empty notebook", async () => {
    routes({ "GET /api/notes": { __status: 403, detail: { reason_code: "folder_unavailable" } } });
    render(NotesView);
    expect(await screen.findByRole("alert")).toHaveTextContent("Notes could not be read");
    expect(screen.queryByText("No notes yet. Make one, or open today's.")).toBeNull();
  });
  it("opens a new note without waiting for the sidebar to refresh", async () => {
    routes({ "POST /api/notes/note": { path: "Gamma.md" } });
    render(NotesView);
    await screen.findByText("Alpha");
    // The index walk never answers: the new note's editor must still open.
    vi.spyOn(api.notes, "list").mockReturnValue(new Promise(() => {}));
    vi.spyOn(api.notes, "read").mockResolvedValue({ ...note, path: "Gamma.md", name: "Gamma", content: "# Gamma\n\n" });
    await fireEvent.click(screen.getByRole("button", { name: "New note" }));
    await fireEvent.input(screen.getByRole("textbox", { name: "New note name" }), { target: { value: "Gamma" } });
    await fireEvent.submit(screen.getByRole("textbox", { name: "New note name" }).closest("form")!);
    expect(await screen.findByRole("textbox", { name: "Note text" })).toHaveValue("# Gamma\n\n");
  });
});
