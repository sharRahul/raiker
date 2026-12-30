/**
 * BUG-340 — where a model's requests are processed, said once for every surface.
 *
 * A runtime on this machine is not the same claim as a model on this machine:
 * Ollama lists its cloud models beside its local ones, and a prompt sent to
 * `gpt-oss:20b-cloud` leaves the device for ollama.com. Device-only wording is
 * therefore earned per model, from the service's own answer
 * (`model_locations`, read from Ollama's `remote_host`), and a model the
 * service did not describe is said to be unverified rather than assumed local.
 */
import type { ModelProfile } from "./apiTypes";
import { providerName } from "./format";
import { isRemoteHost } from "./remoteAccess";

/**
 * What to call the computer Raiker runs on. Read on a phone or tablet through
 * remote access, "this computer" named the wrong one.
 */
export function hostComputer(here: string): string {
  const reading = typeof window === "undefined" ? "" : window.location.hostname;
  return isRemoteHost(reading) ? "Raiker's computer" : here;
}

export type InferenceLocation =
  | { kind: "device" }
  | { kind: "remote"; destination: string }
  /** The owner's own server on this machine; Raiker cannot see past it. */
  | { kind: "own-server" }
  | { kind: "unknown" };

/** What the host calls an endpoint on this machine, in every spelling it uses. */
export const LOCAL_ENDPOINTS = new Set(["local_machine", "local_process", "loopback"]);

/** True when a model's own name says it runs in a provider's cloud. */
function namedCloud(model: string): boolean {
  const lowered = model.trim().toLowerCase();
  return lowered.endsWith("-cloud") || lowered.endsWith(":cloud");
}

/** Where `model`, served through `profile`, is processed. */
export function inferenceLocation(
  profile: Pick<ModelProfile, "provider" | "local_only"> &
    Partial<Pick<ModelProfile, "model_locations" | "endpoint_kind">>,
  model: string,
): InferenceLocation {
  if (profile.provider === "openai-compatible" && LOCAL_ENDPOINTS.has(profile.endpoint_kind ?? "")) return { kind: "own-server" };
  if (!profile.local_only) return { kind: "remote", destination: providerName(profile.provider) };
  const located = profile.model_locations?.[model];
  if (located === "device") return { kind: "device" };
  if (located) return { kind: "remote", destination: located };
  // Not described by the running service. A name that says Cloud is enough to
  // withhold the device claim; anything else is unverified, not local.
  if (namedCloud(model)) return { kind: "remote", destination: "ollama.com" };
  return { kind: "unknown" };
}

/** One sentence naming where a chosen model's requests go. */
export function inferenceSentence(location: InferenceLocation): string {
  if (location.kind === "device") return `It runs on ${hostComputer("this device")}; its requests do not leave it.`;
  if (location.kind === "remote") return `Its requests are sent to ${location.destination}, off ${hostComputer("this device")}.`;
  if (location.kind === "own-server") return `Its requests go to a server on ${hostComputer("this device")}. Raiker cannot see whether that server sends them on.`;
  return `Raiker cannot confirm where it runs, so treat its requests as leaving ${hostComputer("this device")}.`;
}

/**
 * QUI-C04 — the composer's short label for where the next message goes.
 *
 * The same three answers `inferenceSentence` gives, in the few words that fit
 * beside a composer; the full sentence is its tooltip.
 */
export function inferenceLabel(location: InferenceLocation): string {
  if (location.kind === "device") return `Stays on ${hostComputer("this computer")}`;
  if (location.kind === "remote") return `Goes to ${location.destination}`;
  if (location.kind === "own-server") return `Goes to your server on ${hostComputer("this computer")}`;
  return "Where it runs is not confirmed";
}

/**
 * The remote hosts a local runtime's served models reach, de-duplicated.
 * Empty when every model it describes runs on this device.
 */
export function remoteDestinations(
  profile: Partial<Pick<ModelProfile, "model_locations">>,
): string[] {
  const hosts = Object.values(profile.model_locations ?? {}).filter((where) => where !== "device");
  return [...new Set(hosts)];
}

/**
 * QUI-F17 — the composer's label, said for what is about to be sent.
 *
 * Attached files go wherever the message goes, so a remote model with files
 * attached says that the files leave too; a local one says they stay.
 */
export function composerDataLabel(location: InferenceLocation, attachments: number): string {
  if (attachments <= 0) return inferenceLabel(location);
  const files = `${attachments} ${attachments === 1 ? "file" : "files"}`;
  if (location.kind === "device") return `Stays on ${hostComputer("this computer")}, with ${files}`;
  if (location.kind === "remote") return `Goes to ${location.destination}, with ${files}`;
  if (location.kind === "own-server") return `Goes to your server on ${hostComputer("this computer")}, with ${files}`;
  return `Where it runs is not confirmed, with ${files}`;
}
