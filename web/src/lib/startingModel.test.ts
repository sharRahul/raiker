// The first model of a newly connected provider, shared by setup and Add model.
import { afterEach, describe, expect, it, vi } from "vitest";
import { findStartingModel, type StartingModelTry } from "./startingModel";
import { stubFetch } from "./test-helpers";

const LIST = "GET /api/models/openai-hosted/provider-models";
const listed = (models: string[], status = "available", reason_code: string | null = null) => ({
  profile_id: "openai-hosted", provider: "openai", status, reason_code, models,
});

/** Answers each readiness check with `ready` for the models in *working*. */
function stub(list: unknown, working: string[] = []): string[] {
  const checked: string[] = [];
  const fetch = stubFetch({ [LIST]: list });
  const original = fetch.getMockImplementation() as typeof globalThis.fetch;
  fetch.mockImplementation((url: RequestInfo | URL, init?: RequestInit) => {
    if (!String(url).endsWith("/api/model-readiness/check")) return original(url, init);
    const { model } = JSON.parse(String(init?.body)) as { model: string };
    checked.push(model);
    if (model === "gpt-6.1") return Promise.reject(new Error("offline"));
    return Promise.resolve({ ok: true, status: 200, json: async () => ({ ready: working.includes(model) }) } as Response);
  });
  return checked;
}

afterEach(() => vi.unstubAllGlobals());

describe("findStartingModel", () => {
  it("works down the list past a refusal and an error, and says which it is on", async () => {
    const checked = stub(listed(["gpt-6.1", "gpt-6"]), ["gpt-6"]);
    const tries: StartingModelTry[] = [];
    expect(await findStartingModel("openai-hosted", { ontry: (attempt) => tries.push(attempt) })).toEqual({ status: "found", model: "gpt-6" });
    expect(checked).toEqual(["gpt-6.1", "gpt-6"]);
    expect(tries).toEqual([{ model: "gpt-6.1", index: 1, total: 2 }, { model: "gpt-6", index: 2, total: 2 }]);
  });

  it("says how many it tried when none answers", async () => {
    stub(listed(["gpt-6.1", "gpt-6"]));
    expect(await findStartingModel("openai-hosted")).toEqual({ status: "none", tried: 2 });
  });

  it("reports a provider that will not list its models, and tests nothing", async () => {
    const checked = stub(listed([], "authentication_failed", "provider_workspace_required"));
    expect(await findStartingModel("openai-hosted")).toMatchObject({ status: "unlisted", reasonCode: "provider_workspace_required" });
    expect(checked).toEqual([]);
  });

  it("stops between models once the owner has left", async () => {
    let left = false;
    const checked = stub(listed(["gpt-6.1", "gpt-6"]), ["gpt-6"]);
    const outcome = await findStartingModel("openai-hosted", { ontry: () => (left = true), stopped: () => left });
    expect(outcome).toEqual({ status: "stopped" });
    expect(checked).toEqual(["gpt-6.1"]);
  });
});
