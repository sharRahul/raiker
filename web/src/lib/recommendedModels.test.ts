import { expect, it } from "vitest";
import { chatModelsNewestFirst, isChatModel, modelHint, recommendedModels, autoChooseOrder } from "./recommendedModels";

it("leaves out what cannot hold a conversation", () => {
  for (const model of ["gpt-4o-mini-transcribe", "gpt-realtime-2.1", "gpt-audio", "gpt-live-1", "tts-1", "whisper-1",
    "text-embedding-3-large", "omni-moderation-latest", "gpt-image-2", "gpt-realtime-translate"]) {
    expect(isChatModel(model), model).toBe(false);
  }
  expect(isChatModel("gpt-6.2-astra")).toBe(true);
  expect(isChatModel("anthropic/claude-opus-4-5")).toBe(true);
});

it("folds dated snapshots and routing variants into the plain name", () => {
  expect(chatModelsNewestFirst(["gpt-5.4", "gpt-5.4-2026-03-05", "openai/gpt-6:batch", "openai/gpt-6", "x-1214"]))
    .toEqual(["openai/gpt-6", "gpt-5.4", "x-1214"]);
});

it("ranks newest first and keeps a fast choice in the short list", () => {
  const list = recommendedModels(["gpt-4.1-mini", "gpt-5.4", "gpt-6", "gpt-6.1", "gpt-6.2", "gpt-6.3", "gpt-6.3-healthcare"]);
  expect(list[0]).toBe("gpt-6.3");
  expect(list).toContain("gpt-4.1-mini");
  expect(list).not.toContain("gpt-6.3-healthcare");
  expect(list).toHaveLength(5);
});

it("says what a model is for from its name", () => {
  expect(modelHint("gpt-5.4-nano")).toBe("Fastest and cheapest");
  expect(modelHint("gemini-flash")).toBe("Fast and cheap");
  expect(modelHint("gpt-5.5-pro")).toMatch(/Most capable/);
  expect(modelHint("gpt-6.2-astra")).toBe("");
});

describe("autoChooseOrder (setup's automatic choice)", () => {
  it("tries mid-size models newest first, falling back by version before small or large editions", () => {
    const order = autoChooseOrder(["gpt-5.4-nano", "gpt-6.2-sol", "gpt-5.5", "gpt-5.4-mini", "gpt-5.5-pro", "gpt-5.4", "gpt-4o-mini-tts", "gpt-5.5-2026-01-01"]);
    expect(order).toEqual(["gpt-6.2-sol", "gpt-5.5", "gpt-5.4", "gpt-5.4-mini", "gpt-5.5-pro", "gpt-5.4-nano"]);
  });
});
