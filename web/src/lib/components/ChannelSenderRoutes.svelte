<script lang="ts">
  /**
   * 06 §3 — routing rules: which project a verified sender's messages land in.
   *
   * One rule per sender, exact. A sender with no rule follows the channel's own
   * route. "Preview" asks the host where a message would land now and which
   * rule decides it; a rule for a sender later removed from the allowlist is
   * not used, and the preview says so.
   */
  import { api, ApiError } from "../api";
  import type { ChannelRoutePreview, ProjectView } from "../generated/apiContract";
  import { failure } from "../errorCopy";

  type Route = { sender_id: string; project_id: string; session_id: string | null };
  let {
    pairingId,
    senders,
    routes = [],
    revision = null,
    onsaved,
  }: { pairingId: string; senders: string[]; routes?: Route[]; revision?: string | null; onsaved?: () => void | Promise<void> } = $props();

  let projects = $state<ProjectView[]>([]);
  // svelte-ignore state_referenced_locally
  let chosen = $state<Record<string, string>>(Object.fromEntries(routes.map((r) => [r.sender_id, r.project_id])));
  let previews = $state<Record<string, ChannelRoutePreview>>({});
  let busy = $state(false);
  let notice = $state<string | null>(null);
  let problem = $state<string | null>(null);

  $effect(() => { void api.projects().then((listed) => { projects = listed.projects; }).catch(() => {}); });

  const REASONS: Record<string, string> = {
    channel_route_sender_revoked: "this sender is no longer allowed, so its rule is not used",
    channel_route_project_unknown: "its project is gone or archived",
    channel_route_session_unknown: "its conversation is gone",
    channel_route_session_outside_project: "its conversation is not in that project",
    channel_route_ambiguous: "more than one rule names this sender",
  };
  function describe(p: ChannelRoutePreview): string {
    const name = projects.find((x) => x.project_id === p.project_id)?.name ?? p.project_id;
    const where = p.rule === "sender" ? `Lands in ${name} (this sender's rule)` : "Follows the channel's own route";
    return p.reason_code ? `${where}: ${REASONS[p.reason_code] ?? p.reason_code}.` : `${where}.`;
  }

  async function save(): Promise<void> {
    busy = true; notice = null; problem = null;
    const next = Object.entries(chosen).filter(([, project]) => project).map(([sender_id, project_id]) => ({
      sender_id, project_id, session_id: routes.find((r) => r.sender_id === sender_id && r.project_id === project_id)?.session_id ?? null,
    }));
    try {
      await api.setChannelSenderRoutes(pairingId, next, revision);
      notice = next.length ? `${next.length} rule${next.length === 1 ? "" : "s"} saved.` : "No rules: every sender follows the channel's route.";
      previews = {};
      await onsaved?.();
    } catch (error) {
      problem = error instanceof ApiError && error.reasonCode === "channel_conflict"
        ? "This channel changed in another tab. Refresh, then choose again."
        : failure("The rules were not saved", "The previous rules still apply.", "Try again.", error);
    } finally { busy = false; }
  }

  async function preview(sender: string): Promise<void> {
    try { previews = { ...previews, [sender]: await api.previewChannelRoute(pairingId, sender) }; }
    catch (error) { problem = failure("The preview did not load", "Nothing was changed.", "Try again.", error); }
  }
</script>

<section class="routes" aria-label="Routing rules">
  <h3>Routing rules</h3>
  <p class="note">Send one sender's messages to a project. Senders without a rule follow the route above.</p>
  {#each senders as sender (sender)}
    <div class="rule">
      <label>{sender}
        <select bind:value={chosen[sender]} aria-label={`Project for ${sender}`}>
          <option value="">No rule</option>
          {#each projects as project (project.project_id)}<option value={project.project_id}>{project.name}</option>{/each}
        </select>
      </label>
      <button type="button" class="btn btn-ghost btn-sm" onclick={() => void preview(sender)}>Preview</button>
      {#if previews[sender]}<p class="note" role="status">{describe(previews[sender])}</p>{/if}
    </div>
  {/each}
  <button type="button" class="btn btn-soft btn-sm" disabled={busy} onclick={() => void save()}>Save rules</button>
  {#if notice}<p class="note" role="status">{notice}</p>{/if}
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
</section>

<style>
  .routes{display:grid;gap:var(--space-2);justify-items:start}
  h3,p{margin:0}
  .rule{display:flex;gap:var(--space-2);align-items:end;flex-wrap:wrap}
  label{display:grid;gap:var(--space-1);font-size:var(--text-sm)}
  .note{color:var(--text-2);font-size:var(--text-sm)}
  .problem{color:var(--danger);font-size:var(--text-xs)}
</style>
