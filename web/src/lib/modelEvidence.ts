/**
 * What a model proved it can do for Build, in words.
 *
 * Reachable, chat, direct file reads and native tools are four facts. The label
 * names the strongest one proved, and the sentence says what still works, so a
 * model without tools reads as a smaller model rather than a broken one. A
 * direct read is never worded as tool calling.
 */
import type { ModelCapabilityCheck } from "./generated/apiContract";

export interface EvidenceSummary {
  label: string;
  tone: "ok" | "warn" | "neutral";
  detail: string;
  /** Where the owner goes next, when testing again is not the answer. */
  action: { label: string; href: string } | null;
}

const MODELS = { label: "Choose another model", href: "#/models" };

export function evidenceSummary(check: ModelCapabilityCheck | null): EvidenceSummary {
  if (check === null || !check.tested) {
    return {
      label: "Not tested",
      tone: "neutral",
      detail: "Raiker has not tested what this model can do. You can still use it.",
      action: null,
    };
  }
  if (check.reachable === false) {
    return {
      label: "Not reachable",
      tone: "warn",
      detail:
        "The model did not answer, so nothing can run on it now. Your draft and conversations are kept." +
        (check.verified_at ? " The results below are from the last time it did." : ""),
      action: { label: "Check the connection", href: "#/models" },
    };
  }
  if (check.native_tools === "verified") {
    return { label: "Tools verified", tone: "ok", detail: "It can chat, read files and call Raiker's tools.", action: null };
  }
  if (check.direct_read) {
    return {
      label: "Direct reads only",
      tone: "warn",
      detail: "It can chat, and answer about a file you name. It did not call a tool itself, so editing and running commands may not work.",
      action: MODELS,
    };
  }
  if (check.chat) {
    return {
      label: "Chat only",
      tone: "warn",
      detail: "It can chat. It did not call a tool, so it cannot reliably read or change files.",
      action: MODELS,
    };
  }
  return {
    label: "Test failed",
    tone: "warn",
    detail: "The model answered, but with nothing Raiker could use.",
    action: MODELS,
  };
}

const TOOLS: Record<string, string> = {
  verified: "Verified",
  as_text: "Written as text, not called",
  not_called: "Not called",
  refused: "Refused by the server",
  failed: "Called, but did not finish",
};

export function evidenceFacts(check: ModelCapabilityCheck): { label: string; value: string }[] {
  const said = (value: boolean | null, yes: string, no: string) => (value === null ? "Not tested" : value ? yes : no);
  return [
    { label: "Reachable", value: said(check.reachable, "Yes", "No") },
    { label: "Chat", value: said(check.chat, "Works", "Empty reply") },
    { label: "Direct file read", value: said(check.direct_read, "Works", "Did not use the file") },
    { label: "Native tools", value: check.native_tools === null ? "Not tested" : (TOOLS[check.native_tools] ?? "Unknown") },
  ];
}
