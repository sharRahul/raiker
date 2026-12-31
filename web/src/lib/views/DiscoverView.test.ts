import { fireEvent, render, screen, waitFor } from "@testing-library/svelte";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import DiscoverView from "./DiscoverView.svelte";
import { stubFetch } from "../test-helpers";
import { takePersonaDraft } from "../personaHandoff";
import { takeTaskDraft } from "../taskDrafts";

const connector = {
  id: "notion", name: "Notion", description: "Pages and databases.", category: "Work",
  url: "https://mcp.notion.com/mcp", sign_in: "oauth", header: null, header_value: null,
  already_added: false, server_id: null,
};
const skill = { skill_id: "s1", name: "code-review", description: "Reviews a change.", source: "builtin", active: false };

beforeEach(() => {
  window.location.hash = "#/connections?tab=discover";
  stubFetch({ "GET /api/mcp/directory": [connector], "GET /api/skills": { skills: [skill, { ...skill, skill_id: "s2", name: "mine", source: "upload" }] } });
});
afterEach(() => vi.unstubAllGlobals());

it("opens on connectors, so the directory is one click from Connections", async () => {
  render(DiscoverView);
  expect(await screen.findByRole("button", { name: "Connect Notion" })).toBeInTheDocument();
});

it("connects a listed connector: adds it, then opens its sign-in", async () => {
  const opened = vi.fn();
  vi.stubGlobal("open", opened);
  const fetchMock = stubFetch({
    "GET /api/mcp/directory": [connector, { ...connector, id: "stripe", name: "Stripe", description: "Payments." }],
    "GET /api/skills": { skills: [] },
    "POST /api/mcp/servers/remote": { ok: true, server_id: "mcp_n", name: "notion", transport: "http" },
    "POST /api/mcp/servers/mcp_n/sign-in": { ok: true, server_id: "mcp_n", authorize_url: "https://mcp.notion.com/authorize?x=1" },
  });
  render(DiscoverView);
  await fireEvent.input(await screen.findByLabelText("Search connectors"), { target: { value: "notion" } });
  expect(screen.queryByText("Stripe")).toBeNull();
  await fireEvent.click(screen.getByRole("button", { name: "Connect Notion" }));
  await waitFor(() => expect(opened).toHaveBeenCalledWith("https://mcp.notion.com/authorize?x=1", "_blank", "noopener"));
  expect(fetchMock).toHaveBeenCalledWith(
    expect.stringContaining("/api/mcp/servers/remote"),
    expect.objectContaining({ method: "POST", body: JSON.stringify({ name: "notion", endpoint_url: "https://mcp.notion.com/mcp", auth_ref: null }) }),
  );
});

it("offers the skills that ship, not the owner's own", async () => {
  render(DiscoverView);
  await fireEvent.click(screen.getByRole("button", { name: "Skills" }));
  expect(await screen.findByRole("button", { name: "Turn on code-review" })).toBeInTheDocument();
  expect(screen.queryByText("mine")).not.toBeInTheDocument();
});

it("hands a persona and a routine to their own forms without saving either", async () => {
  render(DiscoverView);
  await fireEvent.click(screen.getByRole("button", { name: "Personas" }));
  await fireEvent.click(screen.getByRole("button", { name: "Use Code reviewer" }));
  expect(takePersonaDraft()).toMatchObject({ name: "Reviewer", tool_ceiling: ["files", "git"] });
  await fireEvent.click(screen.getByRole("button", { name: "Routines" }));
  await fireEvent.click(screen.getByRole("button", { name: "Use Week in review" }));
  expect(takeTaskDraft()).toMatchObject({ every: "weekly", weekday: 5 });
});
