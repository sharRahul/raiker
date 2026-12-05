import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { api } from "../../api";
import type { AttachmentPreview } from "../../apiTypes";
import { SourceInspector } from "./sourceInspector.svelte";

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason: Error) => void;
  const promise = new Promise<T>((yes, no) => { resolve = yes; reject = no; });
  return { promise, resolve, reject };
}
const preview = (id: string): AttachmentPreview => ({ attachment_id: id, session_id: "session", filename: id + ".txt", media_type: "text/plain", kind: "text", byte_size: 4, text: "File", rows: [], truncated: false, pdf_url: null, image_url: null, unavailable_reason: null });
let savedNames: string[] = [];
beforeEach(() => {
  vi.useFakeTimers();
  savedNames = [];
  vi.stubGlobal("URL", class extends URL { static createObjectURL = () => "blob:download"; static revokeObjectURL = () => {}; });
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) { savedNames.push(this.download); });
  vi.spyOn(api, "attachmentPreview").mockImplementation(async (_session, id) => preview(id));
});
afterEach(() => { vi.runOnlyPendingTimers(); vi.restoreAllMocks(); vi.unstubAllGlobals(); vi.useRealTimers(); });

it("downloads the file originally requested under its own filename after another preview opens", async () => {
  const pending = deferred<Blob>();
  vi.spyOn(api, "attachmentDownload").mockReturnValueOnce(pending.promise);
  const inspector = new SourceInspector(() => "session", () => {});
  await inspector.openFile("original", "Fallback name");
  const work = inspector.downloadInspected();
  await inspector.openFile("current", "Current file");
  pending.resolve(new Blob(["Original bytes"]));
  await work;
  expect(savedNames).toEqual(["original.txt"]);
  expect(inspector.downloadState).toBe("idle");
  expect(inspector.downloadError).toBeNull();
});

it("does not put a late download error on a newly opened file", async () => {
  const pending = deferred<Blob>();
  vi.spyOn(api, "attachmentDownload").mockReturnValueOnce(pending.promise);
  const inspector = new SourceInspector(() => "session", () => {});
  await inspector.openFile("original", "Original file");
  const work = inspector.downloadInspected();
  await inspector.openFile("current", "Current file");
  pending.reject(new Error("Old download failed"));
  await work;
  expect(inspector.downloadError).toBeNull();
  expect(inspector.preview?.filename).toBe("current.txt");
});

it("does not finish the new file's download when an old download completes", async () => {
  const old = deferred<Blob>();
  const current = deferred<Blob>();
  vi.spyOn(api, "attachmentDownload").mockReturnValueOnce(old.promise).mockReturnValueOnce(current.promise);
  const inspector = new SourceInspector(() => "session", () => {});
  await inspector.openFile("original", "Original file");
  const oldWork = inspector.downloadInspected();
  await inspector.openFile("current", "Current file");
  const currentWork = inspector.downloadInspected();
  old.resolve(new Blob(["Old bytes"]));
  await oldWork;
  expect(inspector.downloadState).toBe("working");
  current.resolve(new Blob(["Current bytes"]));
  await currentWork;
  expect(inspector.downloadState).toBe("done");
  expect(savedNames).toEqual(["original.txt", "current.txt"]);
});

it("does not erase a newer artifact-download error when an older download succeeds", async () => {
  const old = deferred<Blob>();
  vi.spyOn(api, "attachmentDownload").mockReturnValueOnce(old.promise).mockRejectedValueOnce(new Error("Current download failed"));
  const inspector = new SourceInspector(() => "session", () => {});
  const work = inspector.downloadArtifact("old", "Old file");
  await inspector.downloadArtifact("current", "Current file");
  old.resolve(new Blob(["Old bytes"]));
  await work;
  expect(inspector.artifactNotice?.attachmentId).toBe("current");
});

it("does not put an old artifact-download error on a different conversation", async () => {
  let session = "old";
  const old = deferred<Blob>();
  vi.spyOn(api, "attachmentDownload").mockReturnValueOnce(old.promise);
  const inspector = new SourceInspector(() => session, () => {});
  const work = inspector.downloadArtifact("same_id", "Old file");
  session = "current";
  inspector.reset();
  old.reject(new Error("Old download failed"));
  await work;
  expect(inspector.artifactNotice).toBeNull();
});

it("clears an artifact-download notice on a fresh conversation", async () => {
  vi.spyOn(api, "attachmentDownload").mockRejectedValueOnce(new Error("Download failed"));
  const inspector = new SourceInspector(() => "session", () => {});
  await inspector.downloadArtifact("old", "Old file");
  expect(inspector.artifactNotice).not.toBeNull();
  inspector.reset();
  expect(inspector.artifactNotice).toBeNull();
});
