import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../../api";
import type { RecalledMemory, TurnSourceView } from "../../apiTypes";
import { RecallLedger } from "./recallLedger.svelte";
import { SourceInspector } from "./sourceInspector.svelte";
import { InlineSources } from "../build/inlineSources.svelte";

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason: Error) => void;
  const promise = new Promise<T>((yes, no) => { resolve = yes; reject = no; });
  return { promise, resolve, reject };
}
const memory = (text: string): RecalledMemory => ({ memory_id: "m1", turn_id: "t1", text, scope: "owner", pinned: false, reason: "search", source: "owner", revision: "", changed_since_turn: false, expires_at: null });
const source = (title: string): TurnSourceView => ({ source_id: "s1", turn_id: "t1", title, kind: "web", attachment_id: "", openable: true, ordinal: 1, locator: "https://example.org", tool_name: "web_fetch", detail: "" });
afterEach(() => vi.restoreAllMocks());

for (const kind of ["recall", "chat sources", "build sources"] as const) {
  describe(kind, () => {
    it.each(["success", "failure"])("ignores late %s after a conversation switch", async (outcome) => {
      await checkRefresh(kind, outcome, false);
    });
    it.each(["success", "failure"])("keeps the newest refresh in the same session after late %s", async (outcome) => {
      await checkRefresh(kind, outcome, true);
    });
  });
}
async function checkRefresh(kind: "recall" | "chat sources" | "build sources", outcome: string, sameSession: boolean) {
  let session = "old";
  const recall = new RecallLedger(() => session);
  const sources = kind === "chat sources" ? new SourceInspector(() => session, () => {}) : new InlineSources(() => session);
  const refresh = (id: string) => kind === "recall" ? recall.refresh(id) : sources instanceof SourceInspector ? sources.refreshTurnSources(id) : sources.refresh(id);
  const pendingRecall = deferred<Awaited<ReturnType<typeof api.sessionRecall>>>();
  const pendingSources = deferred<Awaited<ReturnType<typeof api.sessionSources>>>();
  vi.spyOn(api, "sessionRecall").mockReturnValueOnce(pendingRecall.promise).mockResolvedValue({ ok: true, session_id: sameSession ? "old" : "current", memories: [memory("Current memory")], disclosures: [] });
  vi.spyOn(api, "sessionSources").mockReturnValueOnce(pendingSources.promise).mockResolvedValue({ session_id: sameSession ? "old" : "current", sources: [source("Current source")] });
  const old = refresh("old");
  if (!sameSession) session = "current";
  await refresh(session);
  if (kind === "recall") {
    if (outcome === "success") pendingRecall.resolve({ ok: true, session_id: "old", memories: [memory("Old memory")], disclosures: [] });
    else pendingRecall.reject(new Error("Old recall failed"));
  } else {
    if (outcome === "success") pendingSources.resolve({ session_id: "old", sources: [source("Old source")] });
    else pendingSources.reject(new Error("Old sources failed"));
  }
  await old;
  if (kind === "recall") expect(recall.forTurn("t1").map((item) => item.text)).toEqual(["Current memory"]);
  else expect(sources.turnSources.map((item) => item.title)).toEqual(["Current source"]);
}

it.each(["forget", "correct"] as const)("does not put an old %s result on a different conversation", async (action) => {
  let session = "old";
  const ledger = new RecallLedger(() => session);
  const old = deferred<Awaited<ReturnType<typeof api.forgetMemory>>>();
  if (action === "forget") vi.spyOn(api, "forgetMemory").mockReturnValueOnce(old.promise);
  else vi.spyOn(api, "editMemory").mockImplementationOnce(async () => { await old.promise; return { ok: true, memory_id: "m1", search_enabled: true, expires_at: null }; });
  const work = action === "forget" ? ledger.forget(memory("Old memory")) : ledger.correct(memory("Old memory"), "Correction");
  session = "current";
  ledger.reset();
  ledger.memories = [memory("Current memory")];
  old.resolve({ ok: true, memory_id: "m1" });
  await work;
  expect(ledger.notice).toBeNull();
  expect(ledger.forTurn("t1").map((item) => item.text)).toEqual(["Current memory"]);
});

it("does not repopulate recall after reset even if the session is revisited", async () => {
  const pending = deferred<Awaited<ReturnType<typeof api.sessionRecall>>>();
  vi.spyOn(api, "sessionRecall").mockReturnValueOnce(pending.promise);
  const ledger = new RecallLedger(() => "same");
  const work = ledger.refresh("same");
  ledger.reset();
  pending.resolve({ ok: true, session_id: "same", memories: [memory("Old memory")], disclosures: [] });
  await work;
  expect(ledger.memories).toEqual([]);
});
