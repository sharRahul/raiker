import { afterEach, expect, it, vi } from "vitest";
import { api } from "../../api";
import type { TurnSourceView } from "../../apiTypes";
import { SourceInspector } from "./sourceInspector.svelte";

type Excerpt = Awaited<ReturnType<typeof api.turnSourceExcerpt>>;

afterEach(() => vi.restoreAllMocks());

it.each(["success", "failure"])("ignores a late %s for the same source ID in a different turn", async (outcome) => {
  let resolve!: (value: Excerpt) => void;
  let reject!: (error: Error) => void;
  const old = new Promise<Excerpt>((yes, no) => { resolve = yes; reject = no; });
  const source = (turn: string): TurnSourceView => ({ source_id: "s1", turn_id: turn, title: turn,
    kind: "web", attachment_id: "", openable: true, ordinal: 1, locator: "https://example.org/" + turn,
    tool_name: "web_fetch", detail: "" });
  const excerpt = (turn: string): Excerpt => ({ ...source(turn), status: "resolved", ok: true,
    excerpt: "Text for " + turn, session_id: "session", highlight_start: -1,
    highlight_length: 0, truncated: false, resolution_method: "recorded_passage" });
  vi.spyOn(api, "turnSourceExcerpt").mockReturnValueOnce(old).mockResolvedValueOnce(excerpt("current"));
  const inspector = new SourceInspector(() => "session", () => {});
  const loading = inspector.openSource(source("old"));
  await inspector.openSource(source("current"));
  if (outcome === "success") resolve(excerpt("old")); else reject(new Error("Old source failed"));
  await loading;
  expect(inspector.source?.turn_id).toBe("current");
  expect(inspector.source?.excerpt).toBe("Text for current");
});
