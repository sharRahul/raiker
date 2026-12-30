import { fireEvent, render, screen, waitFor } from "@testing-library/svelte";
import { afterEach, expect, it, vi } from "vitest";
import { api } from "../api";
import type { SignalSetup as Setup } from "../apiTypes";
import SignalSetup from "./SignalSetup.svelte";

const base: Setup = {
  ok: true, installed: true, version: "0.14.11", number: null, source: null, running: null,
  found_numbers: [], link_state: "idle", link_reason_code: null, code: null,
};
const answers = (...rows: Partial<Setup>[]) => {
  const read = vi.spyOn(api, "signalSetup");
  rows.forEach((row, at) =>
    at === rows.length - 1 ? read.mockResolvedValue({ ...base, ...row }) : read.mockResolvedValueOnce({ ...base, ...row }));
};
afterEach(() => { vi.restoreAllMocks(); vi.useRealTimers(); });

it("shows a code to scan, then the number once the phone has linked", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  answers({}, { link_state: "scan", code: [[1, 1], [0, 1, 1]] }, { number: "+15559990000", source: "raiker", running: true, link_state: "linked" });
  const link = vi.spyOn(api, "linkSignal").mockResolvedValue({ ...base, link_state: "starting" });
  const onchanged = vi.fn();
  render(SignalSetup, { onchanged });
  await fireEvent.click(await screen.findByRole("button", { name: "Link Signal" }));
  expect(link).toHaveBeenCalledOnce();
  const code = await screen.findByRole("img", { name: "Signal linking code" });
  expect(code.getAttribute("viewBox")).toBe("0 0 10 10");
  expect(code.querySelector("path")?.getAttribute("d")).toBe("M4 4h1v1h-1zM5 5h1v1h-1z");
  await vi.advanceTimersByTimeAsync(1600);
  expect(await screen.findByText("+15559990000")).toBeInTheDocument();
  expect(screen.queryByRole("img", { name: "Signal linking code" })).not.toBeInTheDocument();
  expect(onchanged).toHaveBeenCalledOnce();
});

it("says how to install signal-cli when it is missing, and offers no link", async () => {
  answers({ installed: false, version: null });
  render(SignalSetup, { onchanged: vi.fn() });
  expect(await screen.findByText("brew install signal-cli")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Link Signal" })).not.toBeInTheDocument();
});

it("offers a number already linked on this computer", async () => {
  answers({ found_numbers: ["+15559990000"] });
  const save = vi.spyOn(api, "setChannelSecret").mockResolvedValue({} as never);
  render(SignalSetup, { onchanged: vi.fn() });
  await fireEvent.click(await screen.findByRole("button", { name: "Use +15559990000" }));
  await waitFor(() => expect(save).toHaveBeenCalledWith("channel.signal", "RAIKER_SIGNAL_ACCOUNT", "+15559990000"));
});

it("says why linking failed and lets the owner try again", async () => {
  answers({ link_state: "failed", link_reason_code: "signal_link_expired" });
  render(SignalSetup, { onchanged: vi.fn() });
  expect(await screen.findByRole("alert")).toHaveTextContent("the code ran out");
  expect(screen.getByRole("button", { name: "Link Signal" })).toBeEnabled();
});
