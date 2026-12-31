import { waitFor } from "@testing-library/svelte";
import { afterEach, expect, it, vi } from "vitest";
import { ConversationNavigation } from "./conversationNavigation.svelte";
import { mayLeave } from "./leaveGuard";

afterEach(() => vi.restoreAllMocks());

it("keeps other pages and the current conversation available while work runs", () => {
  const navigation = new ConversationNavigation("new-chat", () => true, () => "working");
  const remove = navigation.register();
  try {
    expect(mayLeave("#/memory")).toBe(true);
    expect(mayLeave("#/build?session=build-session")).toBe(true);
    expect(mayLeave("#/new-chat?session=working&turn=current")).toBe(true);
    expect(mayLeave("#/new-chat")).toBe(true);
  } finally { remove(); }
});

it("lets the owner cancel a queued fresh conversation without stopping the turn", async () => {
  vi.spyOn(window, "confirm").mockReturnValue(true);
  const navigation = new ConversationNavigation("build", () => true, () => "working");
  const remove = navigation.register();
  try {
    const verdict = mayLeave("#/build?new=request-1");
    await waitFor(() => expect(navigation.pending).toBe(true));
    navigation.cancel();
    await expect(verdict).resolves.toBe(false);
    expect(navigation.pending).toBe(false);
  } finally { remove(); }
});

it("cancels a queued switch when its view is disposed", async () => {
  vi.spyOn(window, "confirm").mockReturnValue(true);
  const navigation = new ConversationNavigation("new-chat", () => true, () => "working");
  const remove = navigation.register();
  const verdict = mayLeave("#/new-chat?session=other");
  await waitFor(() => expect(navigation.pending).toBe(true));
  remove();
  await expect(verdict).resolves.toBe(false);
  expect(mayLeave("#/new-chat?session=other")).toBe(true);
});

it("asks only when the owner could not come back", async () => {
  const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
  const navigation = new ConversationNavigation("new-chat", () => true, () => "working", () => true);
  const remove = navigation.register();
  try {
    await expect(mayLeave("#/new-chat?session=other")).resolves.toBe(false);
    expect(confirm).toHaveBeenCalledOnce();
  } finally { remove(); }
});
