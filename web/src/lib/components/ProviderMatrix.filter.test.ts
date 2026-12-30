import { fireEvent, render, screen } from "@testing-library/svelte";
import { afterEach, expect, it, vi } from "vitest";
import type { ModelProfile } from "../apiTypes";
import { stubFetch } from "../test-helpers";
import ProviderMatrix from "./ProviderMatrix.svelte";

afterEach(() => vi.unstubAllGlobals());

function profile(provider: string, remote = false): ModelProfile {
  return {
    profile_id: `${provider}-p`, provider, model: "<model>", default_state: "enabled_runtime",
    local_only: !remote, requires_network: remote, endpoint_kind: remote ? "remote_hosted" : "loopback",
    requires_egress_policy: false, requires_budget_policy: false, runtime_gate: null, off_machine: remote,
    selected: false, connection_configured: false, prompt_cache_ttl: null,
  } as unknown as ModelProfile;
}

const PROFILES = [
  profile("ollama"), profile("lm-studio"), profile("openai-compatible"),
  profile("anthropic", true), profile("openai", true), profile("openrouter", true), profile("mistral", true),
];

it("filters providers as you type and says how each one connects (2026-12-14)", async () => {
  stubFetch({});
  render(ProviderMatrix, { profiles: PROFILES });
  const rows = () => document.querySelectorAll(".row[data-provider]").length;
  const all = rows();
  expect(all).toBe(PROFILES.length);
  expect(screen.getAllByText("API key").length).toBeGreaterThan(0);
  expect(screen.getAllByText("On this computer · no key").length).toBeGreaterThan(0);

  const filter = screen.getByTestId("provider-filter");
  await fireEvent.input(filter, { target: { value: "olla" } });
  expect(rows()).toBe(1);
  expect(document.querySelector('.row[data-provider="ollama"]')).not.toBeNull();
  expect(screen.queryByRole("heading", { name: "With an API key" })).not.toBeInTheDocument();
  expect(screen.getByText("1 provider match")).toBeInTheDocument();

  await fireEvent.input(filter, { target: { value: "api key" } });
  expect(rows()).toBe(4);

  await fireEvent.input(filter, { target: { value: "zzz" } });
  expect(screen.getByTestId("provider-filter-empty")).toHaveTextContent(/OpenAI-compatible/);

  await fireEvent.keyDown(filter, { key: "Escape" });
  expect(rows()).toBe(all);
});

it("says where a key comes from and can show the one being typed", async () => {
  stubFetch({});
  render(ProviderMatrix, { profiles: PROFILES });
  expect(screen.getByRole("link", { name: /^Get an OpenAI key/ })).toHaveAttribute("target", "_blank");
  const field = screen.getByLabelText("OpenAI API key");
  expect(field).toHaveAttribute("type", "password");
  await fireEvent.click(screen.getByRole("button", { name: "Show OpenAI key" }));
  expect(field).toHaveAttribute("type", "text");
  expect(screen.getByLabelText("Anthropic API key")).toHaveAttribute("type", "password");
  await fireEvent.click(screen.getByRole("button", { name: "Hide OpenAI key" }));
  expect(field).toHaveAttribute("type", "password");
});
