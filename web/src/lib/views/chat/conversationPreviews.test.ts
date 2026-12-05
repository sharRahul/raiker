import { waitFor } from "@testing-library/svelte";
import { afterEach, expect, it, vi } from "vitest";
import { api } from "../../api";
import type { AttachmentPreview, TurnSourceView } from "../../apiTypes";
import { SourceInspector } from "./sourceInspector.svelte";
import { InlineSources } from "../build/inlineSources.svelte";

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason: Error) => void;
  const promise = new Promise<T>((yes, no) => { resolve = yes; reject = no; });
  return { promise, resolve, reject };
}
const source: TurnSourceView = { source_id: "s1", turn_id: "t1", title: "Source", kind: "web", attachment_id: "", openable: true, ordinal: 1, locator: "https://example.org", tool_name: "web_fetch", detail: "" };
const excerpt = (text: string): Awaited<ReturnType<typeof api.turnSourceExcerpt>> => ({ ...source, status: "resolved", ok: true, excerpt: text, session_id: "session", highlight_start: -1, highlight_length: 0, truncated: false, resolution_method: "recorded_passage" });
const preview = (text: string): AttachmentPreview => ({ attachment_id: "a1", session_id: "session", filename: "notes.txt", media_type: "text/plain", kind: "text", byte_size: 12, text, rows: [], truncated: false, pdf_url: null, image_url: null, unavailable_reason: null });
afterEach(() => vi.restoreAllMocks());

it.each(["success", "failure"])("Build ignores late %s after closing and reopening the same source", async (outcome) => {
  const old = deferred<Awaited<ReturnType<typeof api.turnSourceExcerpt>>>();
  vi.spyOn(api, "turnSourceExcerpt").mockReturnValueOnce(old.promise).mockResolvedValueOnce(excerpt("Current passage"));
  const sources = new InlineSources(() => "session");
  const work = sources.show(source);
  sources.close();
  await sources.show(source);
  if (outcome === "success") old.resolve(excerpt("Old passage")); else old.reject(new Error("Old source failed"));
  await work;
  expect(sources.excerpt?.excerpt).toBe("Current passage");
});

it.each(["success", "failure"])("Chat ignores a late preview %s after reopening the same attachment", async (outcome) => {
  const old = deferred<AttachmentPreview>();
  vi.spyOn(api, "attachmentPreview").mockReturnValueOnce(old.promise).mockResolvedValueOnce(preview("Current file"));
  const inspector = new SourceInspector(() => "session", () => {});
  const work = inspector.openFile("a1", "notes.txt");
  inspector.close();
  await inspector.openFile("a1", "notes.txt");
  if (outcome === "success") old.resolve(preview("Old file")); else old.reject(new Error("Old preview failed"));
  await work;
  expect(inspector.preview?.text).toBe("Current file");
  expect(inspector.previewError).toBeNull();
});

it("Chat revokes stale preview bytes rather than assigning them to a reopened attachment", async () => {
  const bytes = deferred<string>();
  vi.spyOn(api, "attachmentPreview").mockResolvedValue({ ...preview(""), kind: "pdf", pdf_url: "/old.pdf" });
  const loadBytes = vi.spyOn(api, "attachmentPreviewObjectUrl").mockReturnValueOnce(bytes.promise).mockResolvedValueOnce("blob:current");
  const revoke = vi.fn();
  vi.stubGlobal("URL", class extends URL { static revokeObjectURL = revoke; });
  try {
    const inspector = new SourceInspector(() => "session", () => {});
    const work = inspector.openFile("a1", "notes.pdf");
    await waitFor(() => expect(loadBytes).toHaveBeenCalledTimes(1));
    inspector.close();
    await inspector.openFile("a1", "notes.pdf");
    bytes.resolve("blob:old");
    await work;
    expect(inspector.objectUrl).toBe("blob:current");
    expect(revoke).toHaveBeenCalledWith("blob:old");
  } finally { vi.unstubAllGlobals(); }
});

it.each(["success", "failure"])("Chat ignores old generated-file provenance %s after reopening", async (outcome) => {
  const old = deferred<Awaited<ReturnType<typeof api.attachmentProvenance>>>();
  const provenance = (text: string): Awaited<ReturnType<typeof api.attachmentProvenance>> => ({ ...excerpt(text), filename: "notes.txt", attachment_id: "a1" });
  vi.spyOn(api, "attachmentPreview").mockResolvedValue(preview("File"));
  const loadProvenance = vi.spyOn(api, "attachmentProvenance").mockReturnValueOnce(old.promise).mockResolvedValueOnce(provenance("Current provenance"));
  const inspector = new SourceInspector(() => "session", () => {});
  const work = inspector.openGeneratedFile("a1", "notes.txt");
  await waitFor(() => expect(loadProvenance).toHaveBeenCalledTimes(1));
  inspector.close();
  await inspector.openGeneratedFile("a1", "notes.txt");
  if (outcome === "success") old.resolve(provenance("Old provenance")); else old.reject(new Error("Old provenance failed"));
  await work;
  expect(inspector.source?.excerpt).toBe("Current provenance");
});

it("does not let an old file preview replace a web source pane", async () => {
  const old = deferred<AttachmentPreview>();
  vi.spyOn(api, "attachmentPreview").mockReturnValueOnce(old.promise);
  vi.spyOn(api, "turnSourceExcerpt").mockResolvedValue(excerpt("Web passage"));
  const inspector = new SourceInspector(() => "session", () => {});
  const work = inspector.openFile("a1", "notes.txt");
  await inspector.openSource(source);
  old.resolve(preview("Old file"));
  await work;
  expect(inspector.source?.excerpt).toBe("Web passage");
  expect(inspector.preview).toBeNull();
});
