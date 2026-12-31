import type { IconName } from "./icons";

export type ApprovalMode = "manual" | "sandbox" | "accept_edits" | "dont_ask";

/**
 * One set of names, shared by the composer and Permissions.
 *
 * One shared preparation default, with explicit asking and unattended refusal.
 *
 * `dont_ask` is the unattended one (BUG-219): anything not already permitted by
 * a standing rule is **declined** rather than queued. It is the posture for a
 * scheduled run or a background agent. Verified preparation may proceed; an
 * effect still needing a decision is refused instead of queued.
 */
export const APPROVAL_MODES: ReadonlyArray<{
  mode: ApprovalMode;
  label: string;
  /** One line of plain English, shown under the label in the menu. */
  detail: string;
  icon: IconName;
}> = [
  {
    mode: "sandbox",
    label: "Work in the sandbox",
    detail: "Prepare in a verified task copy. Ask before changing the real project or taking consequential actions.",
    icon: "shield",
  },
  {
    mode: "manual",
    label: "Ask first",
    detail: "Anything that needs a decision waits for you.",
    icon: "hand",
  },
  {
    // As in Claude Code: file changes inside the project run without asking
    // and can be undone from the checkpoint; commands and everything else ask.
    mode: "accept_edits",
    label: "Accept edits",
    detail: "Edit files in the project without asking. Commands and everything else still ask.",
    icon: "hand",
  },
  {
    mode: "dont_ask",
    label: "Unattended",
    detail: "For unattended runs: anything needing approval is refused, not queued.",
    icon: "shield",
  },
];
