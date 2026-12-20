/**
 * Item 11 — before sending, a guess at the one permission a message will
 * need, so Chat can offer "Turn on" above the composer instead of after a
 * refusal. Only a hint: nothing is turned on without the owner's click, and
 * a message is never held back by it.
 */
import type { CapabilityGate } from "./apiTypes";

const NEEDS: { capability: string; pattern: RegExp }[] = [
  { capability: "shell_execution", pattern: /\b(run|execute)\b.*\b(command|script|tests?|npm|pytest|make|build)\b|\b(npm|pnpm|yarn|pytest|cargo|make|git) [a-z]/i },
  { capability: "web_fetch_runtime", pattern: /https?:\/\/|\b(fetch|open|read)\b.*\b(url|link|web ?page|website)\b|\bsearch the web\b/i },
  { capability: "file_write_execution", pattern: /\b(write|create|edit|save|update|change|rename|delete)\b.*\b(file|files|folder|\.[a-z]{1,4})\b/i },
];

function off(gate: CapabilityGate): boolean {
  return !gate.runtime_enabled && gate.enforced_enabled !== true;
}

/** The switched-off capability this message seems to need, or null. */
export function neededPermission(text: string, gates: readonly CapabilityGate[] | null): string | null {
  if (gates === null || text.trim().length < 8) return null;
  for (const need of NEEDS) {
    if (!need.pattern.test(text)) continue;
    const gate = gates.find((item) => item.capability === need.capability);
    if (gate && off(gate)) return need.capability;
  }
  return null;
}
