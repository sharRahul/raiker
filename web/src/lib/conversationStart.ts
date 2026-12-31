import { randomId } from "./idempotency";

/** Fresh conversation commands pass through the shell's ordinary navigation guards. */
export function requestNewConversation(surface: "chat" | "build"): void {
  const route = surface === "chat" ? "new-chat" : "build";
  window.location.hash = `#/${route}?new=${randomId()}`;
}

export function newConversationRequestFromHash(hash: string): string | null {
  const value = new URLSearchParams(hash.split("?", 2)[1] ?? "").get("new");
  return value && value.length <= 256 ? value : null;
}
