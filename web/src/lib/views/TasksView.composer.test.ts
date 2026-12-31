import { fireEvent, render, screen, waitFor } from "@testing-library/svelte";
import { afterEach, expect, it, vi } from "vitest";
import { stubFetch } from "../test-helpers";
import { resetModels } from "../models.svelte";
import TasksView from "./TasksView.svelte";

afterEach(() => {
  vi.unstubAllGlobals();
  resetModels();
});

const posts = (mock: ReturnType<typeof stubFetch>) =>
  mock.mock.calls.filter(([url, init]) =>
    String(url).endsWith("/api/tasks") && (init as RequestInit | undefined)?.method === "POST");

it("does nothing on the send key while the task cannot be created", async () => {
  const fetchMock = stubFetch({ "GET /api/tasks": [], "GET /api/models": { profiles: [], chat_profiles: [] } });
  render(TasksView);
  const box = await screen.findByLabelText("What should Raiker do?");
  await fireEvent.keyDown(box, { key: "Enter" });
  await fireEvent.input(box, { target: { value: "Summarise the week" } });
  await waitFor(() => expect(screen.getByRole("button", { name: "Create task" })).toBeDisabled());
  await fireEvent.keyDown(box, { key: "Enter" });
  await fireEvent.keyDown(box, { key: "Enter", shiftKey: true });
  expect(posts(fetchMock)).toHaveLength(0);
});
