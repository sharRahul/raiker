import { failure } from "../../errorCopy";
/**
 * UX-CHAT-01 — the Continuity actions, out of ChatView.
 *
 * UX-CHAT-05 grouped a turn's actions as Conversation, Evidence and
 * Continuity; this is the third group's state machine, with one owner:
 *
 * * **Branch from here** (C14) opens a second conversation from a turn's
 *   checkpoint, so two lines of thought exist side by side. This conversation
 *   keeps every turn it had, and the branch says where it grew from.
 * * **Rewind to before this turn** (B18) resolves the turn's checkpoint and
 *   opens the shared rewind funnel. It performs nothing itself.
 * * **Summarise up to here** (backlog #9) shortens what the *model* is sent and
 *   removes nothing from the transcript, which is why the notice says so
 *   rather than asking for a confirmation.
 *
 * Session resets and newer actions invalidate older reads. A branch opens
 * only while the owner remains on the page that requested it.
 */
import { compressNotice } from "../../threadInsights";
import { api } from "../../api";
import type { ConversationBranchOrigin } from "../../apiTypes";

export class TurnContinuity {
  branchingTurn = $state<string | null>(null);
  /** Where this conversation came from, when it is itself a branch. */
  branchOrigin = $state<ConversationBranchOrigin | null>(null);
  rewindingTurn = $state<string | null>(null);
  /** The checkpoint the rewind panel is open on; null when it is closed. */
  rewindCheckpointId = $state<string | null>(null);
  compactingTurn = $state<string | null>(null);

  private originRequest = 0;
  private actionRequest = 0;

  constructor(
    private readonly session: () => string | null,
    /** No continuity action starts while a turn is streaming. */
    private readonly streaming: () => boolean,
    /** The conversation's one notice line. */
    private readonly notify: (text: string | null) => void,
    /** The rewind panel and the file pane share the right-hand column. */
    private readonly closeSidePanel: () => void,
  ) {}

  reset = () => {
    this.originRequest += 1;
    this.actionRequest += 1;
    this.branchOrigin = null;
    this.branchingTurn = null;
    this.rewindingTurn = null;
    this.compactingTurn = null;
    this.rewindCheckpointId = null;
    this.notify(null);
  };

  closeRewind = () => {
    if (this.rewindingTurn !== null) {
      this.actionRequest += 1;
      this.rewindingTurn = null;
    }
    this.rewindCheckpointId = null;
  };

  private startAction() {
    this.branchingTurn = null;
    this.rewindingTurn = null;
    this.compactingTurn = null;
    return ++this.actionRequest;
  }

  loadBranchOrigin = async (id: string | null) => {
    if (id !== this.session()) return;
    const request = ++this.originRequest;
    const current = () => request === this.originRequest && id === this.session();
    this.branchOrigin = null;
    if (id === null) return;
    try {
      const origin = await api.conversationBranchOrigin(id);
      if (current()) this.branchOrigin = origin.source_session_id ? origin : null;
    } catch {
      if (!current()) return;
      // Lineage is context, not content: a failed read leaves the banner off
      // rather than claiming the conversation is a root when that is unknown.
      this.branchOrigin = null;
    }
  };

  branchFromTurn = async (turnId: string) => {
    const session = this.session();
    if (session === null || this.streaming()) return;
    const request = this.startAction();
    const current = () => request === this.actionRequest && session === this.session();
    const startedHash = window.location.hash;
    const stillHere = () => current() && !this.streaming() && window.location.hash === startedHash;
    this.branchingTurn = turnId;
    this.notify(null);
    try {
      const checkpoints = await api.checkpoints(session);
      if (!stillHere()) return;
      const point = checkpoints.find((checkpoint) => checkpoint.turn_id === turnId);
      if (point === undefined) {
        // No checkpoint means no state to seed a branch from. Saying so is the
        // honest answer; inventing a seed from the transcript is not.
        this.notify("No checkpoint was written for that turn, so there is no point to branch from.");
        return;
      }
      // As Claude Code's rewind restores the conversation: the branch carries
      // the exchanges up to this turn, not only a summary of them.
      const branch = await api.branchConversation(point.checkpoint_id, "", true);
      if (!stillHere()) return;
      window.location.hash = `#/new-chat?session=${encodeURIComponent(branch.session_id)}`;
    } catch (error) {
      if (!current()) return;
      this.notify(
        failure("That conversation was not branched", "This conversation is unchanged.", "Try again.", error),
      );
    } finally {
      if (current()) this.branchingTurn = null;
    }
  };

  rewindFromTurn = async (turnId: string) => {
    const session = this.session();
    if (session === null || this.streaming()) return;
    const request = this.startAction();
    const current = () => request === this.actionRequest && session === this.session();
    this.rewindingTurn = turnId;
    this.notify(null);
    try {
      const checkpoints = await api.checkpoints(session);
      if (!current() || this.streaming()) return;
      const point = checkpoints.find((checkpoint) => checkpoint.turn_id === turnId);
      if (point === undefined) {
        this.notify("No checkpoint was written for that turn, so there is nothing to rewind to.");
        return;
      }
      this.closeSidePanel();
      this.rewindCheckpointId = point.checkpoint_id;
    } catch (error) {
      if (!current()) return;
      this.notify(
        failure("This conversation's checkpoints could not be read", "Rewind is unavailable for now.", "Reopen the conversation to read them again.", error),
      );
    } finally {
      if (current()) this.rewindingTurn = null;
    }
  };

  compactThroughTurn = async (turnId: string, focus?: string) => {
    const session = this.session();
    if (session === null || this.streaming()) return;
    const request = this.startAction();
    const current = () => request === this.actionRequest && session === this.session();
    this.compactingTurn = turnId;
    this.notify(null);
    try {
      const result = await api.compactConversation(session, turnId, focus);
      if (current()) this.notify(compressNotice(result));
    } catch (error) {
      if (!current()) return;
      this.notify(
        failure("That range was not summarised", "The conversation is unchanged.", "Try again.", error),
      );
    } finally {
      if (current()) this.compactingTurn = null;
    }
  };
}
