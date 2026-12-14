import { describe, expect, it, vi } from "vitest";
import { createOnDeviceRecognitionAdapter, installOnDeviceSpeech, onDeviceSpeechStatus } from "./onDevice";

function fakeRecognition(answer: string, installs = true) {
  const instances: Array<Record<string, unknown>> = [];
  class Recognition {
    processLocally = false;
    continuous = false;
    interimResults = false;
    lang = "";
    onresult = null;
    onerror = null;
    onend: (() => void) | null = null;
    started = false;
    constructor() { instances.push(this as unknown as Record<string, unknown>); }
    start() { this.started = true; }
    stop() { this.onend?.(); }
    abort() { this.onend?.(); }
    static available = vi.fn(async () => answer);
    static install = vi.fn(async () => installs);
  }
  return { scope: { SpeechRecognition: Recognition }, Recognition, instances };
}

describe("browser speech, pinned to the device", () => {
  it("asks for on-device processing, never plain availability", async () => {
    const { scope, Recognition } = fakeRecognition("available");
    expect(await onDeviceSpeechStatus("en-GB", scope)).toBe("available");
    expect(Recognition.available).toHaveBeenCalledWith({ langs: ["en-GB"], processLocally: true });
  });

  it("treats a browser with no on-device answer as unavailable", async () => {
    expect(await onDeviceSpeechStatus("en", { SpeechRecognition: class {} })).toBe("unavailable");
    expect(await onDeviceSpeechStatus("en", {})).toBe("unavailable");
    expect(await onDeviceSpeechStatus("en", { webkitSpeechRecognition: class {} })).toBe("unavailable");
    expect(await onDeviceSpeechStatus("en", fakeRecognition("unavailable").scope)).toBe("unavailable");
  });

  it("reports a language pack the browser could fetch", async () => {
    const { scope, Recognition } = fakeRecognition("downloadable");
    expect(await onDeviceSpeechStatus("en", scope)).toBe("downloadable");
    expect(await installOnDeviceSpeech("en", scope)).toBe(true);
    expect(Recognition.install).toHaveBeenCalledWith({ langs: ["en"], processLocally: true });
  });

  it("sets processLocally on every recognition before it starts", () => {
    const { scope, instances } = fakeRecognition("available");
    const adapter = createOnDeviceRecognitionAdapter(scope);
    adapter.start("en", { interim: vi.fn(), final: vi.fn(), end: vi.fn(), error: vi.fn() });
    expect(instances).toHaveLength(1);
    expect(instances[0].processLocally).toBe(true);
    expect(instances[0].started).toBe(true);
  });
});
