import { fireEvent, render, screen } from "@testing-library/svelte";
import { afterEach, expect, it, vi } from "vitest";
import FixCommands from "./components/FixCommands.svelte";
import { unreachableFixCommands } from "./fixCommands";

afterEach(() => vi.unstubAllGlobals());

it("names a health check and the start command, spelled for the platform (2026-12-14)", () => {
  expect(unreachableFixCommands("http://127.0.0.1:8765/", true).map((c) => c.command)).toEqual([
    "Invoke-RestMethod http://127.0.0.1:8765/api/health",
    "raiker-app",
  ]);
  expect(unreachableFixCommands("http://127.0.0.1:8765", false)[0].command).toBe("curl -fsS http://127.0.0.1:8765/api/health");
});

it("copies one command with one press and announces it", async () => {
  const writeText = vi.fn(async () => {});
  vi.stubGlobal("navigator", { ...navigator, clipboard: { writeText } });
  render(FixCommands, { commands: unreachableFixCommands("http://127.0.0.1:8765", false) });
  await fireEvent.click(screen.getByRole("button", { name: "Copy: raiker-app" }));
  expect(writeText).toHaveBeenCalledWith("raiker-app");
  expect(await screen.findByText("Command copied")).toBeInTheDocument();
});
