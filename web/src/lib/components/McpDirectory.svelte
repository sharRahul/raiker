<!--
  Browse connectors: official remote MCP
  servers, each added in one step. Connect adds the server, then opens its own
  sign-in page; the token is kept encrypted on this computer. Its tools still
  wait on its card for you to accept them before Raiker may use them.
-->
<script lang="ts">
  import { onMount } from "svelte";
  import { api, ApiError } from "../api";
  import ConnectorLogo from "./ConnectorLogo.svelte";
  import type { McpDirectoryEntry } from "../generated/apiContract";

  let { onadded }: { onadded?: () => void } = $props();

  let entries = $state<McpDirectoryEntry[] | null>(null);
  let unavailable = $state(false);
  const previewSize = 6;
  let expanded = $state(false);
  let query = $state("");
  let category = $state("All");
  let busy = $state<string | null>(null);
  let error = $state<string | null>(null);
  let notice = $state<string | null>(null);

  const categories = $derived(["All", ...new Set((entries ?? []).map((e) => e.category))].sort((a, b) => (a === "All" ? -1 : b === "All" ? 1 : a.localeCompare(b))));
  const shown = $derived(
    (entries ?? []).filter(
      (e) =>
        (category === "All" || e.category === category) &&
        `${e.name} ${e.description} ${e.category}`.toLowerCase().includes(query.trim().toLowerCase()),
    ),
  );

  async function load() {
    try {
      entries = await api.mcpDirectory();
    } catch {
      // The page's own server list says when the API is unreachable; the
      // directory stays out of the way rather than adding a second alarm.
      entries = null;
      unavailable = true;
    }
  }

  onMount(() => void load());

  async function connect(entry: McpDirectoryEntry) {
    busy = entry.id;
    error = null;
    notice = null;
    try {
      let serverId = entry.server_id;
      if (!serverId) {
        const created = await api.createRemoteMcpServer(entry.id, entry.url, null);
        serverId = created.server_id;
        if (entry.sign_in === "token" && entry.header && entry.header_value) {
          await api.setMcpRemoteHeader(serverId, entry.header, entry.header_value);
        }
      }
      if (entry.sign_in === "oauth") {
        const started = await api.startMcpSignIn(serverId);
        window.open(started.authorize_url, "_blank", "noopener");
        notice = `Finish signing in to ${entry.name} in the tab that opened. Then choose Test on its card under Advanced › MCP servers and review its tools.`;
      } else {
        notice = `Added ${entry.name}. It reads ${entry.header_value} where Raiker runs; set that, then choose Test on its card under Advanced › MCP servers.`;
      }
      await load();
      onadded?.();
    } catch (e) {
      const code = e instanceof ApiError ? (e.reasonCode ?? "") : "";
      error =
        code === "mcp_sign_in_needs_loopback"
          ? `${entry.name} was added. Sign-in works when Raiker is opened on this computer; or run raiker mcp login ${entry.id} in a terminal.`
          : code.startsWith("mcp_sign_in_client_required")
            ? `${entry.name} was added. Google does not let apps register themselves, so it signs in with your own Google OAuth client: open Advanced settings on its card under Advanced › MCP servers, enter the client ID and secret of a Google Cloud OAuth client of type Desktop app, and choose Connect. Raiker remembers it for Google.`
            : `Could not connect ${entry.name}${code ? ` (${code})` : ""}. Check its card under Advanced › MCP servers before trying again.`;
      await load();
      onadded?.();
    } finally {
      busy = null;
    }
  }
</script>

{#if !unavailable}
<section class="directory" aria-labelledby="mcp-directory-h" data-testid="mcp-directory">
  <h2 id="mcp-directory-h">Browse connectors</h2>
  <p class="intro">
    Official remote MCP servers from each service's own developer. Connect adds one and opens its sign-in;
    you then accept the tools Raiker may use on its card under
    <a href="#/connections?tab=advanced&kind=mcp">Advanced › MCP servers</a>.
  </p>
  <div class="filters">
    <input class="input" type="search" bind:value={query} oninput={() => expanded = false} placeholder="Search connectors" aria-label="Search connectors" />
    <select class="select" bind:value={category} onchange={() => expanded = false} aria-label="Category">
      {#each categories as c (c)}<option value={c}>{c}</option>{/each}
    </select>
  </div>
  {#if error}<p class="notice notice-danger" role="alert">{error}</p>{/if}
  {#if notice}<p class="notice notice-ok">{notice}</p>{/if}
  {#if !entries}
    <p class="muted">Loading connectors…</p>
  {:else if shown.length === 0}
    <p class="muted">No connector matches. Add any other server by its address under
    <a href="#/connections?tab=advanced&kind=mcp">Advanced › MCP servers</a>.</p>
  {:else}
    <ul class="grid">
      {#each (expanded ? shown : shown.slice(0, previewSize)) as e (e.id)}
        <li class="card">
          <div class="head">
            <ConnectorLogo id={e.id} name={e.name} />
            <span class="title"><strong>{e.name}</strong><span class="cat">{e.category}</span></span>
          </div>
          <p class="desc">{e.description}</p>
          {#if e.already_added && e.sign_in === "token"}
            <span class="added">Added</span>
          {:else}
            <button
              class="btn btn-sm"
              type="button"
              onclick={() => connect(e)}
              disabled={busy !== null}
              aria-label={`${e.already_added ? "Sign in to" : "Connect"} ${e.name}`}
            >{busy === e.id ? "Connecting…" : e.already_added ? "Sign in" : "Connect"}</button>
          {/if}
        </li>
      {/each}
    </ul>
    {#if shown.length > previewSize}
      <button class="btn btn-ghost" aria-expanded={expanded} onclick={() => expanded = !expanded}>
        {expanded ? "Show fewer connectors" : `Show all ${shown.length} connectors`}
      </button>
    {/if}
  {/if}
</section>
{/if}

<style>
  .directory { margin-top: var(--space-5); }
  h2 { font-size: var(--text-md); margin: 0 0 var(--space-2); }
  .intro, .muted { color: var(--text-2); font-size: var(--text-sm); }
  .filters > * { min-width: 0; }
  .filters .input { flex: 1 1 auto; }
  .filters .select { flex: 0 1 11rem; }
  .filters { display: flex; gap: var(--space-2); margin: var(--space-2) 0 var(--space-3); }
  .grid { list-style: none; padding: 0; margin: 0; display: grid; gap: var(--space-2); grid-template-columns: repeat(auto-fill, minmax(15rem, 1fr)); }
  .card { border: 1px solid var(--border); border-radius: var(--r-md); background: var(--surface); padding: var(--space-3); display: grid; gap: var(--space-2); grid-template-rows: auto 1fr auto; }
  .head { display: flex; gap: var(--space-2); align-items: center; }
  .title { display: grid; gap: 1px; min-width: 0; }
  .cat { font-size: var(--text-xs); color: var(--text-2); }
  .desc { margin: 0; font-size: var(--text-sm); color: var(--text-2); }
  .added { font-size: var(--text-sm); color: var(--text-2); }
  .card .btn { justify-self: start; }
</style>
