import { repositoryChanged } from "../../reasonCodes";
import { failure } from "../../errorCopy";
/**
 * UX-BUILD-01 — Build's approval review, out of BuildView.
 *
 * The decisions this conversation raised, the change each one would make (B14),
 * the hunks a reviewer narrowed it to, the reviewer's own version of a patch
 * (BUG-271), and resolving one. One owner for that state machine; the view
 * supplies the conversation and what to do when a decision lets the parked
 * turn continue.
 *
 * Moved, not changed: the preview is still the same governed read the inbox
 * performs, a lost preview never removes the choices, and a decision that
 * ran once and failed is still told apart from one governance stopped (UX-BUILD-04).
 */
import { editablePatch } from "../../editablePatch";
import { api, ApiError } from "../../api";
import { failedBecause, type DecideOptions } from "../../approvalDecision";
import type { ApprovalView } from "../../apiTypes";
import { publishApprovalResolved } from "../../approvalResume";
import { capabilityLabel } from "../../capabilityModel";

/** BUG-346 — the sentence for `metadata_only:<capability>`, naming the Permissions row. */
export function recordOnlyReason(reason: string): string {
  const capability = reason.replace(/^metadata_only:/, "");
  return `${capabilityLabel(capability)} is off in Permissions. Turn it on there for an accepted action to run.`;
}

export interface ApprovalDiff {
  diff: string | null;
  path: string | null;
  kind: string;
  /** BUG-271 — the proposal's own patch, when the reviewer may rewrite it. */
  editable: string | null;
}

export class ApprovalReview {
  approvals = $state<ApprovalView[]>([]);
  /** The approval a request is in flight for; its controls wait. */
  busy = $state<string | null>(null);
  notice = $state<string | null>(null);
  /** What became of a rule kept with the last decision ("don't ask again"). */
  ruleNote = $state<string | null>(null);
  noticeTurnId = $state<string | null>(null);
  /** B14 — the change itself, per approval, where it was proposed. */
  diffs = $state<Record<string, ApprovalDiff>>({});
  /**
   * B14 — per decision, the hunks the reviewer has accepted. Absent means they
   * have not narrowed this one and Accept means all of it.
   */
  hunks = $state<Record<string, string[] | undefined>>({});
  /**
   * BUG-271 — the reviewer's own version of a proposed patch, per approval,
   * while they are writing it. `undefined` is the resting state.
   */
  edits = $state<Record<string, string | undefined>>({});
  /**
   * BUG-346 — per decision, why accepting it would only record it, from the
   * same detail read as the diff. Absent when Accept applies the change. An
   * owner who accepted a write and found no file had been told only, in a
   * sentence on another page, that resolution was "metadata-only".
   */
  recordOnly = $state<Record<string, string>>({});

  private loadRequest = 0;
  private actionRequest = 0;

  constructor(
    private readonly session: () => string | null,
    /** B2 — continue the turn a decision released. */
    private readonly resumeTurn: (approvalId: string, outcomeStatus: string) => Promise<void>,
    /** Ask the resume watcher to look now, for a decision already spent. */
    private readonly checkNow: () => void,
  ) {}

  /** A new conversation has no decisions. */
  reset = () => {
    this.loadRequest += 1;
    this.actionRequest += 1;
    this.noticeTurnId = null;
    this.hunks = {};
    this.edits = {};
    this.notice = null;
    this.ruleNote = null;
    this.busy = null;
    this.approvals = [];
    this.diffs = {};
    this.recordOnly = {};
  };

  load = async () => {
    const session = this.session();
    if (session === null) return;
    const request = ++this.loadRequest;
    const current = () => request === this.loadRequest && this.session() === session;
    try {
      const pending = await api.approvals();
      if (!current()) return;
      this.approvals = pending.filter((approval) => approval.session_id === session);
    } catch {
      if (!current()) return;
      this.approvals = [];
      this.diffs = {};
      return;
    }
    await this.loadDiffs(current);
  };

  private async loadDiffs(current: () => boolean) {
    const wanted = this.approvals.filter((approval) => this.diffs[approval.approval_id] === undefined);
    const loaded = await Promise.all(
      wanted.map(async (approval) => {
        try {
          const detail = await api.approval(approval.approval_id);
          if (!current()) return null;
          if (!detail.executes_on_approval && detail.metadata_only_notice) {
            this.recordOnly = {
              ...this.recordOnly,
              [approval.approval_id]: detail.metadata_only_notice,
            };
          }
          const shows =
            detail.preview_kind === "file_diff" ||
            detail.preview_kind === "patch" ||
            detail.preview_kind === "git_change";
          // Only a change with a diff gets one. Everything else keeps the
          // inbox's own presentation rather than being forced into this shape.
          return shows
            ? ([
                approval.approval_id,
                // BUG-271 — `editable` decides whether the edit control is
                // offered: only a proposed patch can be corrected as text.
                {
                  diff: detail.diff,
                  path: detail.diff_path,
                  kind: detail.preview_kind,
                  editable: editablePatch(detail.approval.tool_name, detail.arguments),
                },
              ] as const)
            : null;
        } catch {
          // The preview is a convenience on top of the decision. Losing it must
          // not remove the the choices the turn is parked on.
          return null;
        }
      }),
    );
    if (!current()) return;
    this.diffs = {
      ...this.diffs,
      ...Object.fromEntries(loaded.filter((entry) => entry !== null)),
    };
  }

  /**
   * BUG-271 — propose the reviewer's own version instead of this one. The same
   * route Approvals uses: the proposal in front of the reviewer is denied and
   * theirs is raised as a new one. Nothing runs until they accept that.
   */
  proposeEdit = async (approval: ApprovalView) => {
    const patch = this.edits[approval.approval_id];
    if (patch === undefined || this.busy !== null || approval.session_id !== this.session()) return;
    const action = ++this.actionRequest;
    const current = () => action === this.actionRequest && this.session() === approval.session_id;
    this.busy = approval.approval_id;
    this.noticeTurnId = approval.turn_id;
    this.notice = null;
    this.ruleNote = null;
    try {
      await api.replaceApproval(approval.approval_id, {
        patch,
        reason: "edited in the Build workspace",
      });
      if (!current()) return;
      this.edits = { ...this.edits, [approval.approval_id]: undefined };
      this.notice =
        "The proposed change was denied and yours is waiting for your approval. Nothing has run.";
      this.diffs = {};
      await this.load();
    } catch (error) {
      if (!current()) return;
      this.notice =
        failure("That version was not recorded", "The change is still waiting for your review.", "Refresh the review and choose again.", error);
    } finally {
      if (current()) this.busy = null;
    }
  };

  /** QUI-F02 — a question was answered on its card; the parked turn continues. */
  continueAfterAnswer = async (approvalId: string) => {
    const session = this.session();
    const action = this.actionRequest;
    await this.load();
    if (session !== this.session() || action !== this.actionRequest) return;
    await this.resumeTurn(approvalId, "answered");
  };

  /** True once the decision is recorded; the parked turn then continues on its own. */
  resolve = async (approval: ApprovalView, approve: boolean, options: DecideOptions = {}): Promise<boolean> => {
    if (this.busy !== null || this.session() !== approval.session_id) return false;
    let recorded = false;
    const action = ++this.actionRequest;
    const current = () => action === this.actionRequest && this.session() === approval.session_id;
    this.busy = approval.approval_id;
    this.noticeTurnId = approval.turn_id;
    this.notice = null;
    this.ruleNote = null;
    try {
      const accepted = this.hunks[approval.approval_id];
      const result = await api.resolveApproval(approval.approval_id, {
        approve,
        reason: approve ? "accepted in the Build workspace" : "rejected in the Build workspace",
        // B14 — sent only when this reviewer actually narrowed this change.
        ...(approve && accepted !== undefined ? { accepted_hunks: accepted } : {}),
        ...(options.feedback ? { feedback: options.feedback } : {}),
      });
      recorded = true;
      await options.kept?.();
      // BUG-24 — tell every other tab of this browser immediately, so a Chat
      // window showing the same parked turn continues without a reload. This is
      // a hint only: the receiving tab re-checks with the server before acting.
      publishApprovalResolved({
        approvalId: approval.approval_id,
        sessionId: approval.session_id ?? null,
        turnId: result.resume?.turn_id ?? null,
        approved: approve,
      });
      if (!current()) return true;
      this.notice = !approve
        ? options.feedback ? "Declined. Raiker has your note." : "Declined. It did not run."
        : result.executes_action
          ? result.execution?.path
            ? `Applied once — wrote ${result.execution.path}. The previous contents were checkpointed.`
            : // BUG-62 — a capability whose result is a row, not a file, names it.
              result.execution?.receipt
              ? `Applied once — “${result.execution.receipt.title}” now exists. ${result.execution.receipt.label}.`
              : "Applied once, under a fresh capability, policy and posture check."
          : result.not_executed_reason
            ? // BUG-346 — accepted, and an owner switch kept it from running.
              // Name the switch: "decision recorded" alone read as success.
              `Accepted, but nothing was applied — ${recordOnlyReason(result.not_executed_reason)}`
            : "Decision recorded. Raiker re-governs the action before anything runs.";
      await this.load();
      // B2 — the decision closed the tool call the model was waiting on, so the
      // turn it parked picks up from here instead of costing a re-prompt.
      if (current() && result.resume?.resumable) {
        await this.resumeTurn(
          approval.approval_id,
          !approve ? "rejected" : result.executes_action ? "success" : "not_executed",
        );
      }
    } catch (error) {
      if (!current()) return recorded;
      /*
       * UX-BUILD-04 — `target_not_executed` is two different outcomes. If
       * governance stopped the action before it ran, the approval went back to
       * pending and the card stays. If it ran once and failed — a red test is
       * the ordinary case — the decision is spent, the server has handed the
       * failure to the parked turn, and the card must not go on offering
       * Accept. The server says which it was.
       */
      if (error instanceof ApiError && error.decided) {
        recorded = true;
        await options.kept?.();
        if (!current()) return true;
        await this.load();
        if (!current()) return true;
        this.notice = `Approved and run once — it did not succeed (${failedBecause(error.reasonCode)}). The turn continues with the output.`;
        // The watcher yields to a busy inline reviewer. Hand the failed
        // execution back to it before asking it to continue the turn.
        this.busy = null;
        this.checkNow();
      } else if (error instanceof ApiError && error.reasonCode === "approval_repository_changed") {
        this.notice = `${repositoryChanged.plain} ${repositoryChanged.remediation}`;
      } else {
        this.notice =
          failure("The decision was not recorded", "The request is still waiting for you.", "Open it again and decide.", error);
      }
    } finally {
      if (current()) this.busy = null;
    }
    return recorded;
  };
}
