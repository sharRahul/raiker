/**
 * The toolset a composer's next turn is limited to.
 *
 * The conversation's own choice is held by the server, so a turn names a set
 * only when the owner chose one here since the last turn. Until the stored
 * choice has been read nothing is claimed and nothing is sent, and the server
 * keeps applying what it holds: a failed read can never widen a turn.
 */
import { api } from "./api";
import type { ToolsetView } from "./generated/apiContract";

/** What the wire calls "no toolset": every tool the permissions allow. */
export const ALL_TOOLS = "all";

export class ToolsetChoice {
  sets = $state<ToolsetView[]>([]);
  /** Null for all tools. */
  selectedId = $state<string | null>(null);
  state = $state<"loading" | "ready" | "failed">("loading");
  private chosen = $state(false);
  private sessionId: string | null | undefined = undefined;
  private request = 0;

  readonly selected = $derived(this.sets.find((set) => set.toolset_id === this.selectedId) ?? null);
  /** A set is chosen but cannot be read, so its turns have no optional tools. */
  readonly broken = $derived(
    this.state === "ready" && this.selectedId !== null && (this.selected === null || this.selected.problem !== null),
  );

  /** Follow the open conversation. `running`: its first turn just gave it an id. */
  follow(sessionId: string | null, running: boolean): void {
    if (sessionId === this.sessionId) return;
    const born = this.sessionId === null && running;
    this.sessionId = sessionId;
    if (born) return;
    this.chosen = false;
    this.selectedId = null;
    void this.load();
  }

  async load(): Promise<void> {
    const request = ++this.request;
    this.state = "loading";
    try {
      const view = await api.toolsets(this.sessionId ?? undefined);
      if (request !== this.request) return;
      this.sets = Array.isArray(view?.toolsets) ? view.toolsets : [];
      if (!this.chosen) this.selectedId = view?.selected_id ?? null;
      this.state = "ready";
    } catch {
      if (request === this.request) this.state = "failed";
    }
  }

  choose(toolsetId: string | null): void {
    this.selectedId = toolsetId;
    this.chosen = true;
  }

  wire(): { toolset_id?: string } {
    return this.chosen ? { toolset_id: this.selectedId ?? ALL_TOOLS } : {};
  }

  /** The server stored the choice with the turn; later turns need not name it. */
  sent(): void {
    this.chosen = false;
  }
}
