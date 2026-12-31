import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/svelte";
import { afterEach, describe, expect, it, vi } from "vitest";
import { stubFetch } from "../test-helpers";
import LocalModelPick from "./LocalModelPick.svelte";

const TAG = "qwen3.5:9b-q4_K_M";
const PROFILE = "ollama-local-openai-compatible";
const PICK = {
  model: TAG, name: "Qwen3.5 9B", parameters: "9B", download_bytes: 6550825550,
  min_memory_gb: 16, source: "https://ollama.com/library/qwen3.5/tags",
};
const answer = (over: Record<string, unknown> = {}) => ({
  state: "ready", pick: PICK, profile_id: PROFILE, installed_model: null,
  memory_bytes: 16 * 1024 ** 3, free_bytes: 90e9, needed_bytes: 8.7e9, ...over,
});
const operation = (over: Record<string, unknown> = {}) => ({
  operation_id: "op-1", kind: "pull", target: TAG, state: "running", progress_percent: 40, error_code: null, ...over,
});
const base = (over: Record<string, unknown> = {}) => ({
  "GET /api/local-model-pick": answer(),
  "GET /api/model-operations": { items: [] },
  "POST /api/ollama/pull": operation({ state: "queued", progress_percent: null }),
  "POST /api/model-operations/op-1/cancel": operation({ state: "cancelled" }),
  "POST /api/model-readiness/check": { ready: true, summary: "Ready", remediation: "" },
  [`POST /api/models/${PROFILE}/capability-check`]: { reachable: true, chat: true },
  "PUT /api/model-selection": { profile_id: PROFILE, model: TAG },
  "POST /api/local-runtimes/detect": { runtimes: [] },
  ...over,
});
/** Each write the component made, in order. Reads are not actions. */
const writes = (mock: ReturnType<typeof vi.fn>) =>
  mock.mock.calls.filter(([, init]) => (init?.method ?? "GET") !== "GET").map(([url]) => String(url));

afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.useRealTimers(); });

describe("LocalModelPick", () => {
  it("names the exact model, its source, size and memory, and downloads nothing by itself", async () => {
    const mock = stubFetch(base());
    render(LocalModelPick);
    const card = await screen.findByRole("region", { name: "Qwen3.5 9B" });
    expect(card).toHaveTextContent(TAG);
    expect(card).toHaveTextContent("6.6 GB");
    expect(card).toHaveTextContent("16 GB");
    expect(screen.getByRole("link", { name: "ollama.com" })).toHaveAttribute("href", PICK.source);
    expect(screen.getByRole("button", { name: "Download Qwen3.5 9B" })).toBeEnabled();
    expect(writes(mock)).toEqual([]);
  });

  it("downloads on the press, then tests the model, then makes it the default", async () => {
    const routes: Record<string, unknown> = base();
    const mock = stubFetch(routes);
    const onready = vi.fn();
    render(LocalModelPick, { props: { onready } });
    const button = await screen.findByRole("button", { name: "Download Qwen3.5 9B" });
    vi.useFakeTimers({ shouldAdvanceTime: true });
    routes["GET /api/model-operations"] = { items: [operation()] };
    await fireEvent.click(button);
    expect(await screen.findByText("Downloading 40%")).toBeInTheDocument();
    expect(screen.getByRole("progressbar", { name: "Downloading Qwen3.5 9B" })).toHaveAttribute("value", "40");
    expect(writes(mock)).toHaveLength(1);
    routes["GET /api/model-operations"] = { items: [operation({ state: "complete", progress_percent: 100 })] };
    await vi.advanceTimersByTimeAsync(2_100);
    await waitFor(() => expect(onready).toHaveBeenCalledWith(PROFILE, TAG));
    expect(screen.getByText(/is your default model/)).toBeInTheDocument();
    const made = writes(mock);
    expect(made[0]).toContain("/api/ollama/pull");
    expect(made.findIndex((url) => url.includes("capability-check"))).toBeLessThan(made.length - 1);
    expect(made).toHaveLength(4);
  });

  it("cancels a download and changes no default", async () => {
    const routes: Record<string, unknown> = base({ "GET /api/model-operations": { items: [operation()] } });
    const mock = stubFetch(routes);
    render(LocalModelPick);
    // Already running when the card opened: followed, not started again.
    const cancel = await screen.findByRole("button", { name: "Cancel" });
    routes["GET /api/model-operations"] = { items: [operation({ state: "cancelled" })] };
    await fireEvent.click(cancel);
    expect(await screen.findByText(/Download cancelled/)).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Download Qwen3.5 9B" })).toBeInTheDocument();
    expect(writes(mock)).toEqual([expect.stringContaining("/cancel")]);
  });

  it("says why a download failed and lets it be tried again", async () => {
    const routes: Record<string, unknown> = base();
    stubFetch(routes);
    render(LocalModelPick);
    const button = await screen.findByRole("button", { name: "Download Qwen3.5 9B" });
    routes["GET /api/model-operations"] = { items: [operation({ state: "failed", error_code: "ollama_pull_failed" })] };
    await fireEvent.click(button);
    expect(await screen.findByRole("alert")).toHaveTextContent("ollama_pull_failed");
    expect(await screen.findByRole("button", { name: "Download Qwen3.5 9B" })).toBeEnabled();
  });

  it("reports a refused download without claiming one started", async () => {
    stubFetch(base({ "POST /api/ollama/pull": { __status: 403, detail: { reason_code: "gate_manager_required" } } }));
    render(LocalModelPick);
    await fireEvent.click(await screen.findByRole("button", { name: "Download Qwen3.5 9B" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("could not be started");
    expect(screen.queryByRole("progressbar")).not.toBeInTheDocument();
  });

  it("uses an installed model instead of downloading it", async () => {
    const mock = stubFetch(base({ "GET /api/local-model-pick": answer({ state: "installed", installed_model: "qwen3.5:9b-mlx" }) }));
    const onready = vi.fn();
    render(LocalModelPick, { props: { onready } });
    await fireEvent.click(await screen.findByRole("button", { name: "Use Qwen3.5 9B" }));
    await waitFor(() => expect(onready).toHaveBeenCalledWith(PROFILE, "qwen3.5:9b-mlx"));
    expect(writes(mock).some((url) => url.includes("pull"))).toBe(false);
  });

  it("does not make a model that failed its test the default", async () => {
    const mock = stubFetch(base({
      "GET /api/local-model-pick": answer({ state: "installed", installed_model: TAG }),
      [`POST /api/models/${PROFILE}/capability-check`]: { reachable: true, chat: false },
    }));
    const onready = vi.fn();
    render(LocalModelPick, { props: { onready } });
    await fireEvent.click(await screen.findByRole("button", { name: "Use Qwen3.5 9B" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("did not pass its test");
    expect(onready).not.toHaveBeenCalled();
    expect(writes(mock).at(-1)).toContain("capability-check");
    expect(await screen.findByRole("button", { name: "Use Qwen3.5 9B" })).toBeEnabled();
  });

  it.each([
    ["no_fit", { pick: null, memory_bytes: 4 * 1024 ** 3 }, /needs more memory than the 4 GB here/],
    ["no_disk", { free_bytes: 3e9 }, /needs 8\.7 GB free and\s+3\.0 GB is free/],
    ["server_missing", {}, /Install Ollama first/],
    ["server_stopped", {}, /installed but not running/],
  ])("explains %s and offers no download", async (state, over, text) => {
    stubFetch(base({ "GET /api/local-model-pick": answer({ state, ...over }) }));
    render(LocalModelPick);
    expect(await screen.findByText(text)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Download/ })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: /model file/ })).toHaveAttribute("href", "#/models?tab=add&source=huggingface");
  });

  it("notices a server that was started", async () => {
    const routes: Record<string, unknown> = base({ "GET /api/local-model-pick": answer({ state: "server_stopped" }) });
    stubFetch(routes);
    render(LocalModelPick);
    const again = await screen.findByRole("button", { name: "Check again" });
    routes["GET /api/local-model-pick"] = answer();
    await fireEvent.click(again);
    expect(await screen.findByRole("button", { name: "Download Qwen3.5 9B" })).toBeInTheDocument();
  });
});
