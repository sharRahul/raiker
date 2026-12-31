import { existsSync, readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { channelGlyph, mcpServiceId, modelMaker, PROVIDER_MARKS, serviceMark } from "./brandMarks";

const PUBLIC = join(process.cwd(), "public");
const CONFIG = join(process.cwd(), "../raiker/config");
const read = (name: string) => JSON.parse(readFileSync(join(CONFIG, name), "utf8"));

describe("brand marks", () => {
  it("has a mark for every model provider that publishes one", () => {
    const providers = new Set<string>(read("model-profiles.json").profiles.map((row: { provider: string }) => row.provider));
    const missing = [...providers].filter((provider) => !PROVIDER_MARKS[provider]).sort();
    // Neither has a mark of its own; both are drawn in ProviderLogo.
    expect(missing).toEqual(["mlx", "openai-compatible"]);
  });

  it("serves every mark it names, and each is a plain drawing", () => {
    for (const src of Object.values(PROVIDER_MARKS)) expect(existsSync(join(PUBLIC, src)), src).toBe(true);
    for (const folder of ["provider-logos", "connector-logos"]) {
      for (const file of readdirSync(join(PUBLIC, folder)).filter((name) => name.endsWith(".svg"))) {
        expect(readFileSync(join(PUBLIC, folder, file), "utf8"), file).not.toMatch(/<script|\son\w+=|<foreignObject|https?:\/\/(?!www\.w3\.org)/i);
      }
    }
  });

  it.each([
    ["llama3:latest", "Meta"], ["meta-llama/Llama-3.3-70B-Instruct", "Meta"], ["qwen3.5:9b-mlx", "Qwen"],
    ["deepseek-r1-distill-llama-70b", "DeepSeek"], ["gemma4:12b", "Google"], ["openai/gpt-oss-120b", "OpenAI"],
    ["o3-mini", "OpenAI"], ["mixtral-8x7b", "Mistral AI"], ["nvidia/llama-3.1-nemotron-70b", "NVIDIA"], ["phi4", "Microsoft"],
    ["glm-5", "Z.ai"], ["kimi-k2", "Moonshot AI"], ["MiniMax-M2", "MiniMax"], ["grok-4", "xAI"], ["claude-sonnet-5-6", "Anthropic"],
  ])("knows who made %s", (model, maker) => {
    const mark = modelMaker(model);
    expect(mark?.name).toBe(maker);
    expect(existsSync(join(PUBLIC, mark!.src))).toBe(true);
  });

  it("claims no maker it cannot read from the name", () => {
    for (const model of ["my-own-model", "text-only:latest", "ollama-test", "", null]) expect(modelMaker(model)).toBeNull();
  });

  it("finds a directory server's service from its address", () => {
    for (const { id, url } of read("mcp-directory.json").connectors as { id: string; url: string }[]) {
      expect(serviceMark(mcpServiceId("anything", url)), id).toBe(serviceMark(id));
    }
  });

  it("has a mark for every directory server but the one whose site gave none", () => {
    const bare = (read("mcp-directory.json").connectors as { id: string }[]).map((row) => row.id).filter((id) => {
      const src = serviceMark(id);
      return !src || !existsSync(join(PUBLIC, src));
    });
    expect(bare).toEqual(["canva"]);
  });

  it("does not lend a company's mark to a server at another address", () => {
    expect(serviceMark(mcpServiceId("github", "https://github.example.net/mcp"))).toBeUndefined();
    expect(serviceMark(mcpServiceId("slack", "https://203.0.113.9/mcp"))).toBeUndefined();
  });

  it("gives every channel a mark or a drawn icon", () => {
    for (const { connector_id: id } of read("channel-connectors.json").connectors as { connector_id: string }[]) {
      expect(serviceMark(id) ?? channelGlyph(id), id).toBeTruthy();
    }
  });

  it("has a mark for each messaging service", () => {
    for (const id of ["telegram", "slack", "discord", "signal", "teams"]) {
      const src = serviceMark(`channel.${id}`);
      expect(src && existsSync(join(PUBLIC, src)), id).toBe(true);
    }
  });
});
