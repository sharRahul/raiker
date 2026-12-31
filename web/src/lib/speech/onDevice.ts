/**
 * The browser's own speech recognition, used only when it runs on this device.
 *
 * An earlier change kept `SpeechRecognition` out of Raiker because Chrome's default sends
 * the audio to a speech service. Current Chromium can instead recognise on the
 * device (`processLocally`), and says so through `SpeechRecognition.available`.
 * That is the one way this module will use it: the same rule a native client
 * applies when it sets `requiresOnDeviceRecognition` for anything the owner did
 * not explicitly send off the machine. A browser that cannot promise on-device
 * recognition gets nothing here, not a quiet fallback to the cloud.
 *
 * This is the only source file allowed to name the API (`voice.test.ts`).
 */

import { createRecognitionAdapter, resolveSpeechLanguage, type VoiceRecognitionAdapter } from "../voice";

export type OnDeviceStatus = "available" | "downloadable" | "unavailable";

type Options = { langs: string[]; processLocally: true };
type OnDeviceRecognition = {
  new (): { processLocally?: boolean } & Record<string, unknown>;
  available?: (options: Options) => Promise<string>;
  install?: (options: Options) => Promise<boolean>;
};

function recognitionClass(scope: unknown = globalThis): OnDeviceRecognition | undefined {
  // Unprefixed only: the webkit-prefixed constructor predates on-device mode.
  const candidate = (scope as { SpeechRecognition?: unknown }).SpeechRecognition;
  return typeof candidate === "function" ? (candidate as OnDeviceRecognition) : undefined;
}

export function deviceSpeechLanguage(): string {
  return resolveSpeechLanguage("auto", globalThis.navigator?.language ?? "en-US") || "en-US";
}

/** Whether this browser can recognise `lang` without sending audio anywhere. */
export async function onDeviceSpeechStatus(
  lang = deviceSpeechLanguage(),
  scope: unknown = globalThis,
): Promise<OnDeviceStatus> {
  const Recognition = recognitionClass(scope);
  if (!Recognition || typeof Recognition.available !== "function") return "unavailable";
  try {
    const answer = await Recognition.available({ langs: [lang], processLocally: true });
    return answer === "available" ? "available" : answer === "downloadable" || answer === "downloading" ? "downloadable" : "unavailable";
  } catch {
    return "unavailable";
  }
}

let pageStatus: Promise<OnDeviceStatus> | null = null;

/** The answer for this page's language, asked once and shared by every microphone. */
export function pageOnDeviceStatus(): Promise<OnDeviceStatus> {
  pageStatus ??= onDeviceSpeechStatus();
  return pageStatus;
}

/** Forget the cached answer, after the owner installs a language pack. */
export function forgetOnDeviceStatus(): void {
  pageStatus = null;
}

/** Ask the browser to fetch its on-device language pack. The owner clicks for this. */
export async function installOnDeviceSpeech(
  lang = deviceSpeechLanguage(),
  scope: unknown = globalThis,
): Promise<boolean> {
  const Recognition = recognitionClass(scope);
  if (!Recognition || typeof Recognition.install !== "function") return false;
  try {
    return (await Recognition.install({ langs: [lang], processLocally: true })) === true;
  } catch {
    return false;
  }
}

/**
 * A dictation adapter whose every recognition is pinned to the device.
 *
 * `processLocally` is set in the constructor, before `start`, so there is no
 * moment at which an instance exists that could stream audio off the machine.
 */
export function createOnDeviceRecognitionAdapter(scope: unknown = globalThis): VoiceRecognitionAdapter {
  const Recognition = recognitionClass(scope);
  if (!Recognition) return createRecognitionAdapter(undefined);
  class PinnedToDevice extends (Recognition as unknown as new () => Record<string, unknown>) {
    constructor() {
      super();
      this.processLocally = true;
    }
  }
  return createRecognitionAdapter(PinnedToDevice as unknown as Parameters<typeof createRecognitionAdapter>[0]);
}
