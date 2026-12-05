import { askConfirm } from "./confirm.svelte";
import { newConversationRequestFromHash } from "./conversationStart";
import { registerLeaveGuard } from "./leaveGuard";
import { routeFromHash } from "./nav";
import { routeStateFromHash } from "./routeState";

/** Keep a single work view attached to its running turn until that turn settles. */
export class ConversationNavigation {
  pending = $state(false);
  private resolve: ((go: boolean) => void) | null = null;
  private revision = 0;

  constructor(
    private readonly route: "new-chat" | "build",
    private readonly running: () => boolean,
    private readonly session: () => string | null,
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
    if (!this.running() || routeFromHash(nextHash) !== this.route) return true;
    const nextSession = routeStateFromHash(nextHash).sessionId;
    const fresh = newConversationRequestFromHash(nextHash) !== null;
    if (!fresh && (nextSession === null || nextSession === this.session())) return true;
    return this.waitForTurn(this.revision);
  };

  private async waitForTurn(revision: number): Promise<boolean> {
    const confirmed = await askConfirm({
      title: "This conversation is still running",
      body: "Its tools and answer stay in this conversation. Open the selected conversation when this turn finishes, or cancel and keep working here. You can still visit other pages.",
      confirmLabel: "Open when finished",
    });
    if (!confirmed || revision !== this.revision) return false;
    if (!this.running()) return true;
    this.pending = true;
    return new Promise<boolean>((resolve) => { this.resolve = resolve; });
  }
}
