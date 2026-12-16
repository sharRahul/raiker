/**
 * One window sends to a conversation at a time — the composer's hint.
 *
 * Raiker is one owner per instance, so its windows are per *place*: a
 * conversation, a Build task or a project can each have a window of its own
 * (`openWindow` on the desktop bridge; a tab in a browser). Two windows on the
 * same conversation could each start a turn into it, so one of them shows the
 * composer and the others read along with **Send from here**.
 *
 * This is a hint, not the rule. The rule is at the gateway
 * (`raiker/gateway/turn_admission.py`): a second send into a busy conversation
 * is refused there with `turn_in_progress`, whichever window or client sent it.
 * The lease only keeps two windows from both offering Send (review 05 §3).
 *
 * The election is deterministic, so every window reaches the same answer from
 * the same messages:
 * - a window announces itself (`hello`) holding provisionally (generation
 *   -1); peers answer with who holds and the lease **generation**, and any
 *   real holder outranks the newcomer.
 * - a `take` with a higher generation wins; equal generations go to the lower
 *   window id, so two windows taking at once agree on one.
 * - a holder that leaves sends `release`; every window drops it from its peers
 *   and the lowest remaining id takes — exactly one, not every waiter.
 * - a holder repeats `beat` while it holds. A window that crashed or was
 *   killed sends no `release`, so a holder unheard for `HOLDER_TTL_MS` is
 *   treated as having released.
 *
 * Only session ids, a random window id and a counter cross the channel, and
 * only between this origin's own windows.
 */
const CHANNEL = "raiker.conversation-lease";
/** How long a waiting window gives the chosen successor before taking over itself. */
export const ELECTION_MS = 120;
/** How often a holding window says it is still there. */
export const BEAT_MS = 2_000;
/** How long a holder may go unheard before the other windows take over. */
export const HOLDER_TTL_MS = 3 * BEAT_MS;

type Message =
  | { type: "hello"; sessionId: string; from: string }
  | { type: "here"; sessionId: string; from: string; to: string; holder: string | null; gen: number }
  | { type: "take"; sessionId: string; from: string; gen: number }
  | { type: "release"; sessionId: string; from: string; gen: number }
  | { type: "bye"; sessionId: string; from: string }
  | { type: "beat"; sessionId: string; from: string; gen: number };

const windowId = typeof crypto !== "undefined" && "randomUUID" in crypto
  ? crypto.randomUUID()
  : Math.random().toString(36).slice(2);

let channel: BroadcastChannel | null = null;
function open(): BroadcastChannel | null {
  if (channel !== null) return channel;
  if (typeof BroadcastChannel === "undefined") return null;
  channel = new BroadcastChannel(CHANNEL);
  return channel;
}

export class ConversationLease {
  /** The window that may send, as far as this window has heard. */
  private holderId = $state<string | null>(windowId);
  private gen = 0;
  // Bookkeeping only; nothing renders from it.
  // eslint-disable-next-line svelte/prefer-svelte-reactivity
  private peers = new Set<string>();
  private sessionId: string | null = null;
  private election: ReturnType<typeof setTimeout> | null = null;
  private pulse: ReturnType<typeof setInterval> | null = null;
  private heardAt = 0;
  private readonly onMessage = (event: MessageEvent<Message>) => this.receive(event.data);

  constructor() {
    open()?.addEventListener("message", this.onMessage);
    this.pulse = setInterval(() => this.tick(), BEAT_MS);
  }

  /** Beat while holding; take over from a holder that has gone silent. */
  private tick(): void {
    if (this.sessionId === null) return;
    if (this.held) {
      if (this.gen >= 0) open()?.postMessage({ type: "beat", sessionId: this.sessionId, from: windowId, gen: this.gen } satisfies Message);
      return;
    }
    if (this.holderId !== null && Date.now() - this.heardAt > HOLDER_TTL_MS) {
      this.receive({ type: "release", sessionId: this.sessionId, from: this.holderId, gen: this.gen });
    }
  }

  /** True while this window may send to the conversation. */
  get held(): boolean {
    return this.holderId === windowId;
  }

  /** Follow the conversation this pane shows; null for a new chat. */
  watch(sessionId: string | null): void {
    if (sessionId === this.sessionId) return;
    this.release();
    this.sessionId = sessionId;
    // eslint-disable-next-line svelte/prefer-svelte-reactivity
    this.peers = new Set();
    this.gen = 0;
    const ch = open();
    if (sessionId === null || ch === null) {
      // A new chat, or windows that cannot talk: nothing to share.
      this.holderId = windowId;
      return;
    }
    // Optimistic: a window alone on a conversation sends at once. Its claim is
    // provisional (generation -1), so any window already holding outranks it,
    // and two windows opening together settle on the lower id.
    this.gen = -1;
    this.holderId = windowId;
    ch.postMessage({ type: "hello", sessionId, from: windowId } satisfies Message);
  }

  /** Send from this window; any other window on it reads along instead. */
  take(): void {
    if (this.sessionId === null) return;
    this.gen = Math.max(this.gen, 0) + 1;
    this.holderId = windowId;
    open()?.postMessage({ type: "take", sessionId: this.sessionId, from: windowId, gen: this.gen } satisfies Message);
  }

  /** Leave the conversation, for a pane closing or moving to another one. */
  release(): void {
    this.clearElection();
    if (this.sessionId === null) return;
    const ch = open();
    if (this.held) ch?.postMessage({ type: "release", sessionId: this.sessionId, from: windowId, gen: this.gen } satisfies Message);
    else ch?.postMessage({ type: "bye", sessionId: this.sessionId, from: windowId } satisfies Message);
  }

  dispose(): void {
    this.release();
    this.sessionId = null;
    if (this.pulse !== null) clearInterval(this.pulse);
    this.pulse = null;
    open()?.removeEventListener("message", this.onMessage);
  }

  private clearElection(): void {
    if (this.election !== null) clearTimeout(this.election);
    this.election = null;
  }

  private adopt(from: string, gen: number): void {
    if (gen > this.gen || (gen === this.gen && (this.holderId === null || from < this.holderId))) {
      this.gen = gen;
      this.holderId = from;
      this.heardAt = Date.now();
    }
  }

  private receive(message: Message): void {
    if (message.from === windowId || message.sessionId !== this.sessionId) return;
    switch (message.type) {
      case "hello":
        this.peers.add(message.from);
        // The window that was here first keeps sending: a provisional claim
        // becomes a real one before the newcomer hears about it.
        if (this.held && this.gen < 0) this.take();
        open()?.postMessage({
          type: "here", sessionId: message.sessionId, from: windowId, to: message.from,
          holder: this.holderId, gen: this.gen,
        } satisfies Message);
        break;
      case "here":
        if (message.to !== windowId) break;
        this.peers.add(message.from);
        if (message.holder !== null) this.adopt(message.holder, message.gen);
        break;
      case "take":
        this.peers.add(message.from);
        this.adopt(message.from, message.gen);
        break;
      case "release": {
        this.peers.delete(message.from);
        if (this.holderId !== message.from) break;
        this.holderId = null;
        this.gen = Math.max(this.gen, message.gen);
        const next = [...this.peers, windowId].sort()[0];
        if (next === windowId) {
          this.take();
        } else {
          // The chosen window may itself have gone without a word; if nobody
          // has taken the lease after a while, this one does.
          const sessionId = this.sessionId;
          this.clearElection();
          this.election = setTimeout(() => {
            this.election = null;
            if (this.sessionId === sessionId && this.holderId === null) this.take();
          }, ELECTION_MS * 2);
        }
        break;
      }
      case "beat":
        this.peers.add(message.from);
        if (message.from === this.holderId) this.heardAt = Date.now();
        else this.adopt(message.from, message.gen);
        break;
      case "bye":
        this.peers.delete(message.from);
        break;
    }
  }
}
