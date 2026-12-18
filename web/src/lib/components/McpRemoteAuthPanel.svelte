<!--
  A remote MCP server's sign-in and request headers, the way Claude's custom
  connectors work: Connect opens the server's own sign-in page in the browser,
  and the token it returns is kept in the encrypted vault. Headers are for a
  server that wants an API key or another header instead; a ${VARIABLE} value
  is read where Raiker runs, any other value is kept encrypted. Values are
  never shown again — only names and where each value comes from.
-->
<script lang="ts">
  import { onMount } from "svelte";
  import { api, ApiError } from "../api";
  import type { McpRemoteAuth } from "../generated/apiContract";

  let {
    serverId,
    serverName,
    clientId = "",
    clientSecret = "",
    onchange,
  }: {
    serverId: string;
    serverName: string;
    clientId?: string;
    clientSecret?: string;
    onchange?: () => void;
  } = $props();

  let auth = $state<McpRemoteAuth | null>(null);
  let busy = $state(false);
  let waiting = $state(false);
  let error = $state<string | null>(null);
  let notice = $state<string | null>(null);
  let headerName = $state("");
  let headerValue = $state("");
  let ownClientId = $state("");
  let ownClientSecret = $state("");
  let advanced = $state(false);

  const REASONS: Record<string, string> = {
    mcp_sign_in_needs_loopback:
      "Sign-in works when Raiker is opened on this computer (127.0.0.1). Open Raiker here, or run raiker mcp login in a terminal.",
    mcp_sign_in_not_offered:
      "This server does not offer sign-in. If it takes an API key, add it as a header below.",
    mcp_sign_in_client_id_required:
      "This server does not let apps register themselves. Ask its owner for an OAuth client ID and enter it under Advanced settings.",
    mcp_sign_in_pkce_unsupported:
      "This server's sign-in does not support the secure (PKCE) flow Raiker requires.",
    mcp_sign_in_client_required:
      "This server signs in with your own Google OAuth client. Enter the client ID and secret of a Google Cloud OAuth client of type Desktop app under Advanced settings, then choose Connect. Raiker remembers it for Google.",
    mcp_header_name_invalid: "A header name is letters, digits and - only, such as X-Api-Key.",
    mcp_header_reserved: "Raiker sets that header itself for every request. Choose another header.",
    mcp_header_value_invalid: "A header value is one line, up to 8 KB.",
    mcp_header_limit: "A server can have at most 16 headers.",
    connector_vault:
      "The encrypted vault is not set up, so nothing can be kept for this server. Use a ${VARIABLE} value, or set up the vault first.",
  };

  function explain(e: unknown, fallback: string): string {
    const code = e instanceof ApiError ? (e.reasonCode ?? "") : "";
    const key = Object.keys(REASONS).find((k) => code === k || code.startsWith(k));
    return key ? REASONS[key] : `${fallback}${code ? ` (${code})` : ""}.`;
  }

  async function load() {
    try {
      auth = await api.mcpRemoteAuth(serverId);
    } catch (e) {
      error = explain(e, "Could not read this server's sign-in");
    }
  }

  // The browser returns to Raiker in another tab; look again when this one is back.
  function onFocus() {
    if (!waiting) return;
    void load().then(() => {
      if (auth?.signed_in) {
        waiting = false;
        notice = `Signed in to ${serverName}. Choose Test to connect and review its tools.`;
        onchange?.();
      }
    });
  }

  onMount(() => {
    void load();
    window.addEventListener("focus", onFocus);
    return () => window.removeEventListener("focus", onFocus);
  });

  async function signIn() {
    busy = true;
    error = null;
    notice = null;
    try {
      const started = await api.startMcpSignIn(
        serverId,
        (ownClientId || clientId).trim() || undefined,
        ownClientSecret || clientSecret || undefined,
      );
      waiting = true;
      window.open(started.authorize_url, "_blank", "noopener");
      notice = `Finish signing in to ${serverName} in the tab that opened, then come back here.`;
    } catch (e) {
      error = explain(e, `Could not start signing in to ${serverName}`);
    } finally {
      busy = false;
    }
  }

  async function signOut() {
    busy = true;
    error = null;
    try {
      auth = await api.signOutMcpServer(serverId);
      notice = `Signed out of ${serverName}. Its token was removed from this computer.`;
      onchange?.();
    } catch (e) {
      error = explain(e, "Could not sign out");
    } finally {
      busy = false;
    }
  }

  async function addHeader(event: Event) {
    event.preventDefault();
    const name = headerName.trim();
    if (!name || !headerValue) return;
    busy = true;
    error = null;
    notice = null;
    try {
      auth = await api.setMcpRemoteHeader(serverId, name, headerValue.trim());
      headerName = "";
      headerValue = "";
      notice = `${serverName} is sent ${name} from now on.`;
    } catch (e) {
      error = explain(e, `Could not save ${name}`);
    } finally {
      busy = false;
    }
  }

  async function removeHeader(name: string) {
    busy = true;
    error = null;
    try {
      auth = await api.removeMcpRemoteHeader(serverId, name);
      notice = `${name} is no longer sent to ${serverName}.`;
    } catch (e) {
      error = explain(e, `Could not remove ${name}`);
    } finally {
      busy = false;
    }
  }
</script>

<div class="remote-auth" data-testid="mcp-remote-auth">
  <div class="sign-in">
    {#if auth?.signed_in}
      <span class="state ok">Signed in</span>
      <button class="btn btn-sm" type="button" onclick={signOut} disabled={busy}>Sign out</button>
    {:else}
      <span class="state">{auth?.token_reference ? `Token from ${auth.token_reference}` : "Not signed in"}</span>
      <button class="btn btn-sm btn-primary" type="button" onclick={signIn} disabled={busy}>
        {waiting ? "Waiting for sign-in…" : "Connect"}
      </button>
    {/if}
  </div>
  {#if error}<p class="notice notice-danger" role="alert">{error}</p>{/if}
  {#if notice}<p class="notice notice-ok">{notice}</p>{/if}

  <details bind:open={advanced}>
    <summary>Advanced settings</summary>
    <div class="client">
      <label>OAuth client ID (optional)
        <input bind:value={ownClientId} autocomplete="off" spellcheck="false" />
      </label>
      <label>OAuth client secret (optional)
        <input type="password" bind:value={ownClientSecret} autocomplete="new-password" />
      </label>
    </div>

    <p class="muted">
      Request headers ({auth?.headers.length ?? 0}). Write a value as <code>{"${VARIABLE}"}</code> to read it
      where Raiker runs; any other value is kept encrypted and never shown again.
    </p>
    {#if auth?.headers.length}
      <ul class="headers">
        {#each auth.headers as h (h.name)}
          <li>
            <code>{h.name}</code>
            <span class="muted">{h.source === "environment" ? `from ${h.variable}` : "stored, encrypted"}</span>
            <button
              class="btn btn-sm"
              type="button"
              onclick={() => removeHeader(h.name)}
              disabled={busy}
              aria-label={`Remove header ${h.name} from ${serverName}`}
            >Remove</button>
          </li>
        {/each}
      </ul>
    {/if}
    <form class="header-form" onsubmit={addHeader}>
      <label>Header
        <input bind:value={headerName} placeholder="X-Api-Key" autocomplete="off" spellcheck="false" />
      </label>
      <label>Value
        <input type="password" bind:value={headerValue} placeholder={"${ACME_API_KEY}"} autocomplete="new-password" />
      </label>
      <button class="btn btn-sm" type="submit" disabled={busy || !headerName.trim() || !headerValue}>Add header</button>
    </form>
  </details>
</div>

<style>
  .remote-auth { margin-top: var(--space-3); display: grid; gap: var(--space-2); }
  .sign-in { display: flex; align-items: center; gap: var(--space-2); }
  .state { font-size: var(--text-sm); color: var(--text-2); }
  .state.ok { color: var(--ok, var(--text-1)); font-weight: 600; }
  details summary { cursor: pointer; color: var(--text-2); font-size: var(--text-sm); font-weight: 600; }
  .client, .header-form { display: flex; flex-wrap: wrap; gap: var(--space-2); align-items: flex-end; margin-top: var(--space-2); }
  label { display: grid; gap: 0.2rem; font-size: var(--text-xs); color: var(--text-2); }
  .headers { list-style: none; padding: 0; margin: var(--space-2) 0 0; display: grid; gap: 0.3rem; }
  .headers li { display: flex; align-items: center; gap: var(--space-2); font-size: var(--text-sm); }
  .muted { color: var(--text-2); font-size: var(--text-xs); }
</style>
