/** Named toolsets: the Permissions page, the composer's choice and a channel's. */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/svelte";
import { beforeEach, describe, expect, it, vi } from "vitest";

const read = vi.fn();
const create = vi.fn();
const update = vi.fn();
const remove = vi.fn();
const setChannel = vi.fn();
vi.mock("../api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../api")>();
  return { ...actual, api: { ...actual.api,
    toolsets: (...args: unknown[]) => read(...args), createToolset: (...args: unknown[]) => create(...args),
    updateToolset: (...args: unknown[]) => update(...args), deleteToolset: (...args: unknown[]) => remove(...args),
    setChannelToolset: (...args: unknown[]) => setChannel(...args),
  } };
});

import { ApiError } from "../api";
import type { ToolsetView } from "../generated/apiContract";
import { ToolsetChoice } from "../toolsetChoice.svelte";
import ChannelToolset from "./ChannelToolset.svelte";
import ToolsetChip from "./ToolsetChip.svelte";
import ToolsetOptions from "./ToolsetOptions.svelte";
import Toolsets from "./Toolsets.svelte";

const set = (over: Partial<ToolsetView> = {}): ToolsetView => ({
  toolset_id: "research", name: "Research", description: "Reads and searches.", tools: ["read_file", "web_search"],
  builtin: true, problem: null, used_by_channels: [], used_by_conversations: 0, ...over,
});
const OWN = set({ toolset_id: "toolset_1", name: "Read only", builtin: false, tools: ["read_file"], used_by_channels: ["Phone"], used_by_conversations: 2 });
const TOOLS = [
  { tool: "read_file", label: "Read file", group: "Files" }, { tool: "web_search", label: "Search the web", group: "Web" },
];
const answer = (selected: string | null = null, toolsets = [set(), OWN]) => ({ toolsets, tools: TOOLS, selected_id: selected });

beforeEach(() => {
  for (const mock of [read, create, update, remove, setChannel]) mock.mockReset().mockResolvedValue({ ok: true });
  read.mockResolvedValue(answer());
  HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) { this.setAttribute("open", ""); };
});

describe("the composer's toolset", () => {
  const settled = async (choice: ToolsetChoice) => waitFor(() => expect(choice.state).toBe("ready"));

  it("names a set on the wire only for a choice made here", async () => {
    read.mockResolvedValue(answer("research"));
    const choice = new ToolsetChoice();
    choice.follow("sess_1", false);
    await settled(choice);
    expect(read).toHaveBeenCalledWith("sess_1");
    expect(choice.selected?.name).toBe("Research");
    expect(choice.wire()).toEqual({});
    choice.choose(null);
    expect(choice.wire()).toEqual({ toolset_id: "all" });
    choice.sent();
    expect(choice.wire()).toEqual({});
  });

  it("follows a new chat into its conversation, and never into another one", async () => {
    const choice = new ToolsetChoice();
    choice.follow(null, false);
    await settled(choice);
    choice.choose("research");
    choice.follow("sess_new", true);
    expect(choice.selectedId).toBe("research");
    choice.choose("toolset_1");
    choice.follow("sess_other", false);
    expect(choice.selectedId).toBeNull();
    expect(choice.wire()).toEqual({});
    await settled(choice);
  });

  it("claims and sends nothing when the stored set could not be read", async () => {
    read.mockRejectedValue(new Error("offline"));
    const choice = new ToolsetChoice();
    choice.follow("sess_1", false);
    await waitFor(() => expect(choice.state).toBe("failed"));
    expect(choice.wire()).toEqual({});
    render(ToolsetChip, { props: { choice } });
    expect(screen.queryByTestId("toolset-chip")).toBeNull();
  });

  it("says that a removed set offers no optional tools", async () => {
    read.mockResolvedValue(answer("toolset_gone"));
    const choice = new ToolsetChoice();
    choice.follow("sess_1", false);
    await settled(choice);
    render(ToolsetChip, { props: { choice } });
    expect(screen.getByTestId("toolset-chip")).toHaveTextContent("no optional tools are offered");
    await fireEvent.click(screen.getByRole("button", { name: "Use all tools" }));
    expect(choice.wire()).toEqual({ toolset_id: "all" });
  });

  it("offers each set as one choice", async () => {
    const choice = new ToolsetChoice();
    choice.follow(null, false);
    await settled(choice);
    const onchosen = vi.fn();
    render(ToolsetOptions, { props: { choice, onchosen } });
    expect(screen.getByRole("menuitemradio", { name: "All tools" })).toHaveAttribute("aria-checked", "true");
    await fireEvent.click(screen.getByRole("menuitemradio", { name: "Read only" }));
    expect(choice.wire()).toEqual({ toolset_id: "toolset_1" });
    expect(onchosen).toHaveBeenCalled();
  });
});

describe("Permissions › Toolsets", () => {
  it("lists the sets with what uses them, and leaves the built-in ones alone", async () => {
    render(Toolsets);
    const list = within(await screen.findByRole("list", { name: "Toolsets" }));
    expect(list.getByText(/Used by Phone, 2 conversations/)).toBeInTheDocument();
    expect(list.queryByRole("button", { name: "Edit Research" })).toBeNull();
    expect(list.getByRole("button", { name: "Copy Research" })).toBeInTheDocument();
  });

  it("saves a copy with the tools chosen", async () => {
    render(Toolsets);
    await fireEvent.click(await screen.findByRole("button", { name: "Copy Research" }));
    await fireEvent.click(screen.getByLabelText("Search the web"));
    await fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(create).toHaveBeenCalledWith({ name: "Research copy", description: "Reads and searches.", tools: ["read_file"] }));
  });

  it("says what loses its tools before a set is removed, and why one in use stays", async () => {
    remove.mockRejectedValue(new ApiError(409, "toolset_in_use", "toolset_in_use"));
    render(Toolsets);
    await fireEvent.click(await screen.findByRole("button", { name: "Edit Read only" }));
    await fireEvent.click(screen.getByRole("button", { name: "Remove…" }));
    expect(screen.getByText(/2 conversations use this toolset. They will have no optional tools/)).toBeInTheDocument();
    await fireEvent.click(screen.getByRole("button", { name: "Remove Read only" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("A channel uses this toolset");
  });
});

describe("a channel's toolset", () => {
  it("saves with the revision it was read at, and says when that is old", async () => {
    render(ChannelToolset, { props: { pairingId: "pair_1", toolsetId: null, revision: "r1" } });
    const select = await screen.findByLabelText(/Tools it may use/);
    setChannel.mockRejectedValueOnce(new ApiError(409, "channel_conflict", "channel_conflict"));
    await fireEvent.change(select, { target: { value: "research" } });
    expect(setChannel).toHaveBeenCalledWith("pair_1", "research", "r1");
    expect(await screen.findByRole("alert")).toHaveTextContent("changed in another tab");
  });

  it("says when its set is gone", async () => {
    render(ChannelToolset, { props: { pairingId: "pair_1", toolsetId: "toolset_gone" } });
    expect(await screen.findByText(/messages here get no optional tools/)).toBeInTheDocument();
  });
});
