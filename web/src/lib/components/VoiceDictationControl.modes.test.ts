import { fireEvent, render, screen, waitFor } from "@testing-library/svelte";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { forgetOnDeviceStatus } from "../speech/onDevice";
import VoiceDictationControl from "./VoiceDictationControl.svelte";

beforeEach(() => forgetOnDeviceStatus());
afterEach(() => vi.unstubAllGlobals());

function stubRecognition(answer: string) {
  const install = vi.fn(async () => true);
  let current = answer;
  class Recognition {
    processLocally = false;
    start = vi.fn();
    stop = vi.fn();
    abort = vi.fn();
    static available = vi.fn(async () => current);
    static install = vi.fn(async () => { current = "available"; return install(); });
  }
  vi.stubGlobal("SpeechRecognition", Recognition);
  return Recognition;
}

it("asks the browser only on a click, then dictates on this device", async () => {
  const Recognition = stubRecognition("available");
  render(VoiceDictationControl, { draft: "", runtime: "unavailable", onchange: vi.fn(), showPrivacy: false });
  const mic = screen.getByRole("button", { name: "Dictate" });
  await new Promise((resolve) => setTimeout(resolve, 0));
  // Never on load: some Chromium builds crash the page on this call.
  expect(Recognition.available).not.toHaveBeenCalled();
  await fireEvent.click(mic);
  await waitFor(() => expect(screen.getByRole("button", { name: "Done dictating" })).toBeInTheDocument());
  expect(Recognition.available).toHaveBeenCalledWith(expect.objectContaining({ processLocally: true }));
  expect(screen.getByText(/recognised by this browser on this device\. Nothing is sent anywhere/)).toBeInTheDocument();
});

it("offers the browser's language pack when it is only downloadable", async () => {
  const Recognition = stubRecognition("downloadable");
  render(VoiceDictationControl, { draft: "", runtime: "unavailable", onchange: vi.fn() });
  const mic = screen.getByRole("button", { name: "Dictate" });
  await fireEvent.click(mic);
  const use = await screen.findByTestId("voice-use-device");
  await fireEvent.click(use);
  expect(Recognition.install).toHaveBeenCalledWith(expect.objectContaining({ processLocally: true }));
  await waitFor(() => expect(screen.getByRole("button", { name: "Done dictating" })).toBeInTheDocument());
});

it("never asks the browser when a speech engine is set up", async () => {
  const Recognition = stubRecognition("available");
  const { container } = render(VoiceDictationControl, { draft: "", runtime: "local", onchange: vi.fn(), showPrivacy: false });
  await new Promise((resolve) => setTimeout(resolve, 0));
  // Asked, but a configured engine wins: the disclosure stays the engine's.
  expect(container.textContent).toMatch(/speech runtime on this machine/);
  expect(container.textContent).not.toMatch(/recognised by this browser/);
  expect(Recognition.available).not.toHaveBeenCalled();
});

it("names the cloud service the audio goes to", () => {
  render(VoiceDictationControl, {
    draft: "", runtime: "cloud", cloudLabel: "Groq", onchange: vi.fn(), showPrivacy: false,
  });
  expect(screen.getByText(/Audio is sent to Groq to be transcribed/)).toBeInTheDocument();
});
