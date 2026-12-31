<!--
  Connect one provider: its key, and nothing else in the way.

  Add model draws this as its second step and Reconnect draws it in a dialog of
  its own, so there is one form. Everything most owners never touch (a custom
  endpoint, backup keys, a workspace ID, a usage key) is under Advanced, and a
  refusal that names one of those fields opens it.

  The key is stored once, in this instance's encrypted vault, and is never read
  back into the page.
-->
<script lang="ts">
  import { untrack } from "svelte";
  import { providerName } from "../../format";
  import { saveConnection } from "../../providerConnections";
  import type { ProviderErrorGuidance } from "../../providerErrors";
  import type { ModelProfile } from "../../apiTypes";
  import { brand } from "./providerBrands";

  let {
    profile,
    advanced = false,
    saving = $bindable(false),
    onsaved,
    oncancel,
    onleave,
  }: {
    profile: ModelProfile;
    /** Open with Advanced showing, for a refusal that names a field in it. */
    advanced?: boolean;
    saving?: boolean;
    onsaved: () => void | Promise<void>;
    oncancel?: () => void;
    /** A link in a refusal is taking the owner to another page. */
    onleave?: () => void;
  } = $props();

  const uid = $props.id();
  const b = $derived(brand(profile.provider));
  const custom = $derived(profile.provider === "openai-compatible");
  const takesKey = $derived(b.authMethods.includes("apikey"));
  const name = $derived(providerName(profile.provider));

  let apiKey = $state("");
  let shown = $state(false);
  let adminApiKey = $state("");
  // Not a credential: the owner has to be able to read it back and compare it
  // with the provider's console, so it is never masked.
  let workspaceId = $state("");
  let endpoint = $state("");
  let label = $state(untrack(() => profile.connection_label ?? ""));
  let backupKeys = $state<string[]>(["", "", ""]);
  let removeBackups = $state(false);
  // The server reports only the variable's name; its value never arrives here.
  let useEnvironment = $state(false);
  // BUG-349 — off by default and prefilled, so saving again keeps it.
  let allowLinkLocal = $state(untrack(() => profile.allows_link_local === true));
  let open = $state(untrack(() => advanced));
  let error = $state<string | null>(null);
  let guidance = $state<ProviderErrorGuidance | null>(null);

  /** A first connection needs its key, or its address; a saved one, any change. */
  const ready = $derived(
    !profile.connection_configured
      ? custom ? endpoint.trim() !== "" : apiKey.trim() !== "" || useEnvironment
      : [endpoint, apiKey, adminApiKey, workspaceId, label, ...backupKeys].some((value) => value.trim() !== "") ||
        removeBackups ||
        useEnvironment ||
        allowLinkLocal !== (profile.allows_link_local === true),
  );

  async function submit(event: SubmitEvent) {
    event.preventDefault();
    if (saving || !ready) return;
    saving = true;
    error = null;
    guidance = null;
    const outcome = await saveConnection(profile.profile_id, {
      endpoint,
      apiKey,
      adminApiKey,
      workspaceId,
      label,
      useEnvironmentCredential: useEnvironment,
      allowLinkLocal,
      backupApiKeys: removeBackups ? [] : backupKeys.some((key) => key.trim()) ? backupKeys.filter((key) => key.trim()) : null,
    });
    saving = false;
    if (outcome.ok) {
      apiKey = adminApiKey = workspaceId = endpoint = "";
      backupKeys = ["", "", ""];
      await onsaved();
      return;
    }
    guidance = outcome.guidance;
    // BUG-274 — the answer names a field, so the section holding it opens.
    if (outcome.workspaceRefused) open = true;
    if (guidance === null) {
      error =
        outcome.status !== null
          ? `${name} was not connected (${outcome.status}${outcome.reasonCode ? `: ${outcome.reasonCode}` : ""}). Nothing was saved. Check the key, then try again.`
          : `${name} was not connected. Nothing was saved. Check that Raiker is running, then try again.`;
    }
  }
</script>

<form class="connect" aria-busy={saving} onsubmit={submit}>
  {#if custom}
    <!-- A server of the owner's own is its address first, then a key if the
         server wants one. -->
    <label class="field">
      <span class="field-label">Endpoint</span>
      <input class="input" type="url" placeholder="http://127.0.0.1:8000/v1" bind:value={endpoint} data-autofocus />
    </label>
  {/if}

  {#if takesKey && !useEnvironment}
    <div class="field">
      <div class="key-label">
        <label class="field-label" for={`${uid}-key`}>{b.credentialLabel}</label>
        {#if b.loginUrl}
          <a href={b.loginUrl} target="_blank" rel="noopener noreferrer">{b.loginLabel}<span class="sr-only"> (opens in your browser)</span></a>
        {/if}
      </div>
      <div class="key-box">
        <input
          id={`${uid}-key`}
          class="input"
          type={shown ? "text" : "password"}
          placeholder={b.credentialLabel.toLowerCase().includes("optional") ? "(optional)" : "Paste your key"}
          spellcheck="false"
          autocapitalize="off"
          autocomplete="new-password"
          aria-describedby={b.hint ? `${uid}-hint` : undefined}
          bind:value={apiKey}
          data-autofocus={custom ? undefined : true}
        />
        <button type="button" class="btn btn-ghost btn-sm" aria-label={shown ? "Hide key" : "Show key"} onclick={() => (shown = !shown)}>
          {shown ? "Hide" : "Show"}
        </button>
      </div>
    </div>
  {/if}
  {#if b.hint}<p class="hint" id={`${uid}-hint`}>{b.hint}</p>{/if}

  {#if takesKey && profile.environment_credential_env}
    <label class="check">
      <input class="switch-input" type="checkbox" bind:checked={useEnvironment} />
      <span>
        Use the key from <code>{profile.environment_credential_env}</code>
        <small>(already set where Raiker runs; it stays there)</small>
      </span>
    </label>
  {/if}

  <button type="button" class="sso-toggle" onclick={() => (open = !open)} aria-expanded={open}>
    {open ? "Hide advanced" : "Advanced"}
  </button>
  {#if open}
    <div class="advanced">
      {#if custom}
        <label class="field">
          <span class="field-label">Name <small>(optional, for example Home GPU)</small></span>
          <input class="input" type="text" maxlength="40" placeholder="OpenAI-compatible" bind:value={label} />
        </label>
        <!-- BUG-349 (D3) — a cloud metadata address is refused whatever this says. -->
        <label class="check">
          <input class="switch-input" type="checkbox" bind:checked={allowLinkLocal} data-testid="allow-link-local" />
          <span>
            Allow a link-local address
            <small>(169.254.x.x or fe80::, only for a server you own on a direct cable)</small>
          </span>
        </label>
      {:else}
        {#if profile.provider === "anthropic"}
          <!-- BUG-274 — an identity-linked key acts inside one workspace. -->
          <label class="field">
            <span class="field-label">Workspace ID <small>(identity-linked keys only)</small></span>
            <input
              class="input" type="text" placeholder="wrkspc_…" spellcheck="false"
              autocapitalize="off" autocomplete="off" bind:value={workspaceId}
            />
          </label>
        {/if}
        <label class="field">
          <span class="field-label">Custom endpoint <small>(leave blank for provider default)</small></span>
          <input class="input" type="url" placeholder="https://…" bind:value={endpoint} />
        </label>
        {#if takesKey}
          <!-- When the key above is rate limited or out of quota, the request
               moves to the next one. -->
          <fieldset class="field backups">
            <legend class="field-label">Backup keys <small>(optional, tried in order when a key is rate limited or out of quota)</small></legend>
            {#each [0, 1, 2] as slot (slot)}
              <input
                class="input" type="password" autocomplete="new-password"
                aria-label={`Backup key ${slot + 1}`} placeholder={`Backup key ${slot + 1}`} bind:value={backupKeys[slot]}
              />
            {/each}
            {#if (profile.backup_key_count ?? 0) > 0}
              <label class="check">
                <input type="checkbox" bind:checked={removeBackups} />
                Remove the {profile.backup_key_count} saved backup key{profile.backup_key_count === 1 ? "" : "s"}
              </label>
            {/if}
          </fieldset>
        {/if}
        {#if profile.provider === "openai" || profile.provider === "anthropic"}
          <label class="field">
            <span class="field-label">Organization usage admin key <small>(optional)</small></span>
            <input class="input" type="password" placeholder="Admin key for usage reports" bind:value={adminApiKey} autocomplete="new-password" />
            <small>Used only to read organization usage. Raiker never uses this key for model calls.</small>
          </label>
        {/if}
      {/if}
    </div>
  {/if}

  {#if error}<p class="error" role="alert">{error}</p>{/if}
  {#if guidance}
    <div class="signin-guidance" role="alert">
      <p class="message">{guidance.message}</p>
      <p>{guidance.fix}</p>
      {#if guidance.href}<a href={guidance.href} onclick={onleave}>{guidance.linkLabel} →</a>{/if}
      <p class="code">Reason code: <code>{guidance.code}</code></p>
    </div>
  {/if}

  <div class="actions">
    <button type="submit" class="btn btn-primary signin-connect" disabled={saving || !ready}>
      {saving ? "Connecting…" : "Connect"}
    </button>
    {#if oncancel}<button type="button" class="btn btn-ghost" disabled={saving} onclick={oncancel}>Cancel</button>{/if}
  </div>
  <!-- The key is *sent*, to this provider, with each request; saying it never
       leaves this device was not true. -->
  <p class="foot">
    {custom
      ? "Your key is encrypted on this computer and is sent only to this server, with each request."
      : `Your key is encrypted on this computer and is sent only to ${name}, with each request. What you ask goes there too, and ${name} bills your account.`}
  </p>
</form>

<style>
  .connect, .advanced { display: grid; gap: var(--space-3); }
  p { margin: 0; }
  .field { display: grid; gap: 0.3rem; }
  .field-label { font-size: var(--text-sm); font-weight: 500; }
  .field-label small, .field > small, .check small { color: var(--text-3); font-size: var(--text-xs); font-weight: 400; }
  .key-label { display: flex; align-items: baseline; justify-content: space-between; flex-wrap: wrap; gap: var(--space-2); }
  .key-label a { display: inline-flex; align-items: center; gap: 0.25rem; min-height: 24px; font-size: var(--text-sm); }
  .key-box { display: flex; align-items: center; gap: var(--space-2); }
  .key-box .input { flex: 1; min-width: 0; }
  .hint, .foot { color: var(--text-2); font-size: var(--text-sm); }
  .foot { color: var(--text-3); font-size: var(--text-xs); }
  .check { display: flex; align-items: flex-start; gap: 0.5rem; font-size: var(--text-sm); color: var(--text-2); }
  .check input { margin-top: 0.2rem; }
  .check small { display: block; }
  .backups { border: 0; padding: 0; margin: 0; }
  .sso-toggle {
    justify-self: start; min-height: 24px; padding: 0; border: 0; background: none;
    color: var(--text-2); font: inherit; font-size: var(--text-sm); text-decoration: underline; cursor: pointer;
  }
  .actions { display: flex; gap: var(--space-2); }
  .error { color: var(--danger); font-size: var(--text-sm); }
  .signin-guidance { display: grid; gap: 0.3rem; padding: var(--space-3); border: 1px solid var(--border); border-radius: var(--r-md); font-size: var(--text-sm); }
  .message { font-weight: 500; }
  .code { color: var(--text-3); font-size: var(--text-xs); }
</style>
