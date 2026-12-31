import { askConfirm } from "./confirm.svelte";
import { newConversationRequestFromHash } from "./conversationStart";
import { registerLeaveGuard } from "./leaveGuard";
import { routeFromHash } from "./nav";
import { routeStateFromHash } from "./routeState";

/**
 * Moving to another conversation while one is answering.
 *
 * A running turn goes on out of view, so opening another conversation asks
 * nothing (owner's request, 2026-12-31). In the moment before the turn has a
 * conversation to come back to, the switch waits for that and then goes. Only
 * a conversation the owner could not come back to, an incognito one, asks.
 */
export class ConversationNavigation {
  pending = $state(false);
  private resolve: ((go: boolean) => void) | null = null;
  private revision = 0;

  constructor(
    private readonly route: "new-chat" | "build",
    private readonly held: () => boolean,
    private readonly session: () => string | null,
    private readonly asks: () => boolean = () => false,
  ) {}

  register = (): (() => void) => {
    const remove = registerLeaveGuard(this.guard);
    return () => { remove(); this.cancel(); };
  };

  cancel = (): void => {
    this.revision += 1;
    this.settle(false);
  };

  complete = (): void => { this.settle(true); };

  private settle(go: boolean): void {
    const resolve = this.resolve;
    this.resolve = null;
    this.pending = false;
    resolve?.(go);
  }

  private guard = (nextHash: string): boolean | Promise<boolean> => {
    // A later navigation supersedes an earlier queued choice.
    this.cancel();
    if (!this.held() || routeFromHash(nextHash) !== this.route) return true;
    const nextSession = routeStateFromHash(nextHash).sessionId;
    const fresh = newConversationRequestFromHash(nextHash) !== null;
    if (!fresh && (nextSession === null || nextSession === this.session())) return true;
    return this.waitForTurn(this.revision);
  };

  private async waitForTurn(revision: number): Promise<boolean> {
    if (this.asks()) {
      const confirmed = await askConfirm({
        title: "This incognito chat is still answering",
        body: "Incognito chats are not in your chat list, so you could not come back to this answer. Open the other chat when it finishes, or cancel and stay here.",
        confirmLabel: "Open when finished",
      });
      if (!confirmed || revision !== this.revision) return false;
      if (!this.held()) return true;
    }
    this.pending = true;
    return new Promise<boolean>((resolve) => { this.resolve = resolve; });
  }
}
