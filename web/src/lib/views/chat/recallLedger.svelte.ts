/**
 * UX-CHAT-01 — C17's recall ledger, out of ChatView.
 *
 * What Raiker remembered for each turn of this conversation, and the two
 * corrections an owner can make from under an answer. Loaded with the
 * transcript and refreshed after a correction, so the strip says what Raiker
 * knows now rather than what it knew when the turn ran. A failed read leaves
 * the strip absent: recall that cannot be shown must never be implied.
 */
import { api } from "../../api";
import type { RecalledMemory, TurnMemoryDisclosure } from "../../apiTypes";

export class RecallLedger {
  memories = $state<RecalledMemory[]>([]);
  // MEM-MODE-02 — which recall mode and backend each turn ran under.
  disclosures = $state<TurnMemoryDisclosure[]>([]);
  notice = $state<string | null>(null);

  private refreshRequest = 0;
  private actionRequest = 0;

  constructor(private readonly session: () => string | null) {}

  refresh = async (id: string) => {
    if (this.session() !== id) return;
    const request = ++this.refreshRequest;
    const current = () => request === this.refreshRequest && this.session() === id;
    try {
      const recall = await api.sessionRecall(id);
      if (!current()) return;
      this.memories = recall.memories;
      this.disclosures = recall.disclosures ?? [];
    } catch {
      if (!current()) return;
      this.memories = [];
      this.disclosures = [];
    }
  };

  /** A new conversation starts with nothing recalled and nothing to report. */
  reset = () => {
    this.refreshRequest += 1;
    this.actionRequest += 1;
    this.memories = [];
    this.disclosures = [];
    this.notice = null;
  };

  disclosureFor = (turnId: string | undefined): TurnMemoryDisclosure | null => {
    if (turnId === undefined || turnId === "") return null;
    return this.disclosures.find((disclosure) => disclosure.turn_id === turnId) ?? null;
  };

  forTurn = (turnId: string | undefined): RecalledMemory[] => {
    if (turnId === undefined || turnId === "") return [];
    return this.memories.filter((memory) => memory.turn_id === turnId);
  };

  forget = async (memory: RecalledMemory) => {
    const session = this.session();
    const action = ++this.actionRequest;
    const current = () => action === this.actionRequest && this.session() === session;
    this.notice = null;
    try {
      await api.forgetMemory(memory.memory_id);
      if (!current()) return;
      this.notice = "Forgotten.";
    } catch {
      if (!current()) return;
      this.notice = "That memory was not forgotten. Raiker still recalls it. Try again, or forget it in Memory.";
    }
    if (current() && session !== null) await this.refresh(session);
  };

  correct = async (memory: RecalledMemory, text: string) => {
    if (text === "" || text === memory.text) return;
    const session = this.session();
    const action = ++this.actionRequest;
    const current = () => action === this.actionRequest && this.session() === session;
    this.notice = null;
    try {
      await api.editMemory(memory.memory_id, text);
      if (!current()) return;
      this.notice = "Corrected.";
    } catch {
      if (!current()) return;
      this.notice = "That memory was not corrected. The old wording is still kept. Try again, or edit it in Memory.";
    }
    if (current() && session !== null) await this.refresh(session);
  };
}
