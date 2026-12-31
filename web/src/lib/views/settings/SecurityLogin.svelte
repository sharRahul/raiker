<script lang="ts">
  import { announceNoticesChanged } from "../../noticeDestination";
  import { grantSummary } from "../../limitRules";
  import { announcePermissionsChanged } from "../../permissionSync";
  import { api, auth, getToken, health as runtimeHealth, setToken, ApiError } from "../../api";
  import type { HealthView } from "../../api";
  import type {
    CapabilityContainmentView,
    ContainedSubject,
    CredentialLifecycle,
    McpFinding,
    SecurityHealth,
    StandingGrant,
  } from "../../apiTypes";

  // Security & Login settings section: Vault Key configuration (masked + reveal +
  // status pill + elevated re-auth to save) and MFA enrollment. Exercises the
  // governed backend directly; no fabricated state.
  import FormDialog from "../../components/FormDialog.svelte";
  import RemoteAccessSettings from "../../components/RemoteAccessSettings.svelte";
  import WorkspaceKeySettings from "../../components/WorkspaceKeySettings.svelte";
  import { askConfirm } from "../../confirm.svelte";
  import { relativeTime } from "../../format";
  import type { DeviceSessionView } from "../../generated/apiContract";
  import { withFreshMfa } from "../../remoteAccess";
  import {
    APPROVAL_TIMEOUT_CHOICES,
    APPROVAL_TIMEOUT_KEY,
    approvalTimeoutMinutes,
  } from "../../approvalTimeout";

  /*
   * QUI-L09 / QUI-L03 — Security as rows: a label, the current value and one
   * action. The forms behind the actions open in a dialog, one at a time, so
   * the page is a short list rather than five forms open at once.
   */
  type Panel =
    | "password"
    | "mfa"
    | "devices"
    | "encryption"
    | "vault"
    | "scan"
    | "monitored"
    | "grants";
  let panel = $state<Panel | null>(null);
  let securityActionPending = $state(false);
  async function runSecurityAction(action: () => Promise<void>) {
    if (securityActionPending) return;
    securityActionPending = true;
    try {
      await action();
    } finally {
      securityActionPending = false;
    }
  }
  function openPanel(next: Panel) {
    notice = null;
    panel = next;
  }

  let vaultState = $state<string>("missing");
  let mfaEnrolled = $state(false);
  // Until the server has answered, a row says so rather than showing its
  // default ("Off", "0 signed in") as if it were the account's state.
  let settingsLoaded = $state(false);
  // What each part of the page knows so far. Until a read comes back the page
  // says it is reading, and a read that failed says so: neither is "None".
  type ReadState = "reading" | "read" | "failed";
  let sessionsRead = $state<ReadState>("reading");
  let grantsRead = $state<ReadState>("reading");
  let findingsRead = $state<ReadState>("reading");
  let containmentRead = $state<ReadState>("reading");
  let storageRead = $state<ReadState>("reading");
  const readValue = (state: ReadState, value: string) =>
    state === "reading" ? "Reading…" : state === "failed" ? "Couldn't be read" : value;
  let requireMfaForVault = $state(false);
  let notice = $state<{ kind: "ok" | "error"; text: string } | null>(null);

  // Vault key editor
  let keyInput = $state("");
  let revealed = $state(false);

  // A Fernet key is 32 random bytes, URL-safe base64 encoded (44 chars ending in
  // "="). Generating one client-side (Web Crypto) mirrors
  // `Fernet.generate_key()` so a user without the CLI can produce a valid key
  // instead of guessing the format (FIX-07). The key never leaves the browser
  // until the user chooses to save it through the governed, elevated flow below.
  function generateVaultKey() {
    const bytes = new Uint8Array(32);
    crypto.getRandomValues(bytes);
    let binary = "";
    for (const b of bytes) binary += String.fromCharCode(b);
    keyInput = btoa(binary).replace(/\+/g, "-").replace(/\//g, "_");
    revealed = true;
    notice = { kind: "ok", text: "A new key was generated. Keep a copy, enter your password, then choose Save key." };
  }
  let elevatePassword = $state("");
  let mfaForVault = $state("");
  let busy = $state(false);

  // MFA enrollment
  let enrollUri = $state<string | null>(null);
  // The one-time recovery codes enrollment issues. The server keeps only their
  // hashes, so this is the one moment they can be read; recovering a password
  // from the lock screen without the authenticator needs one of them.
  let backupCodes = $state<string[]>([]);
  let activateCode = $state("");

  // Password reset
  let oldPassword = $state("");
  let newPassword = $state("");
  let changingPassword = $state(false);

  // Active device sessions (BUG-358: where each one is, and how it signed in)
  let sessions = $state<DeviceSessionView[]>([]);
  // Fresh proof for resetting or turning off MFA: the password and a current code.
  let freshPassword = $state("");
  let freshCode = $state("");
  let mfaResetting = $state(false);
  // BUG-358 — a change to two-step sign-in changes remote access with it, so the
  // Remote access rows read the host again whenever MFA changes here.
  let remoteRefresh = $state(0);
  let credentials = $state<CredentialLifecycle[]>([]);
  let findings = $state<McpFinding[]>([]);
  let health = $state<SecurityHealth[]>([]);
  let storageHealth = $state<HealthView | null>(null);
  // BUG-77 — the same three facts for every capability family: what is
  // contained, why, and the one control that clears it.
  let containment = $state<CapabilityContainmentView | null>(null);
  let containmentBusy = $state("");

  const containedCount = $derived(containment?.subjects.filter((subject) => subject.state !== "active").length ?? 0);

  async function loadContainment() {
    try { containment = await api.capabilityContainment(); containmentRead = "read"; }
    catch { containment = null; containmentRead = "failed"; }
  }

  async function containSubject(
    subject: ContainedSubject,
    action: "pause" | "kill" | "resume",
  ) {
    containmentBusy = `${subject.capability}:${subject.subject_id}`;
    try {
      await api.setCapabilityContainment(subject.capability, subject.subject_id, action);
      announceNoticesChanged();
      await loadContainment();
    } catch {
      notice = { kind: "error", text: "That containment change was refused. Reload and try again." };
    } finally {
      containmentBusy = "";
    }
  }
  let breachPassword = $state("");
  let breachOptIn = $state(false);

  // QUI-P06 — how long an unanswered approval waits. The server reads the same
  // key whenever it raises an approval, so this row shows what is in force.
  let approvalTimeout = $state<number | null>(null);
  let timeoutBusy = $state(false);
  async function saveApprovalTimeout(minutes: number) {
    const previous = approvalTimeout;
    timeoutBusy = true;
    notice = null;
    approvalTimeout = minutes;
    try {
      const current = await api.settings();
      await api.putSettings(
        { ...current.settings, [APPROVAL_TIMEOUT_KEY]: minutes },
        current.revision,
        { [APPROVAL_TIMEOUT_KEY]: current.settings[APPROVAL_TIMEOUT_KEY] },
      );
    } catch {
      approvalTimeout = previous;
      notice = { kind: "error", text: "The approval time limit was not saved. Nothing changed." };
    } finally {
      timeoutBusy = false;
    }
  }

  // Scoped standing approval grants (ZT-5): user-owned, expiry-bound, revocable.
  let grants = $state<StandingGrant[]>([]);
  let grantActionType = $state("");
  let grantRiskCeiling = $state("medium");
  let grantUntilRevoked = $state(false);
  let grantScope = $state("*");

  async function loadGrants() {
    try {
      grants = (await api.standingGrants()).grants;
      grantsRead = "read";
    } catch {
      grants = [];
      grantsRead = "failed";
    }
  }

  async function createGrant() {
    notice = null;
    try {
      await api.createStandingGrant({
        action_type: grantActionType.trim(),
        risk_ceiling: grantRiskCeiling,
        scope_pattern: grantScope.trim() || "*",
        until_revoked: grantUntilRevoked && grantRiskCeiling === "low",
      });
      grantActionType = "";
      grantUntilRevoked = false;
      grantScope = "*";
      notice = { kind: "ok", text: "Standing grant created." };
      await loadGrants();
    } catch (e) {
      notice = { kind: "error", text: message(e, "The grant was not created; nothing new was allowed. Check the details, then create it again.") };
    }
  }

  async function revokeGrant(grantId: string) {
    try {
      await api.revokeStandingGrant(grantId);
      announcePermissionsChanged("rules");
      await loadGrants();
    } catch (e) {
      notice = { kind: "error", text: message(e, "The grant was not revoked and still applies. Reload this page and choose Revoke again.") };
    }
  }

  async function load() {
    try {
      const s = await api.settings();
      vaultState = s.status.vault;
      mfaEnrolled = s.status.mfa_enrolled;
      settingsLoaded = true;
      requireMfaForVault = Boolean(
        (s.settings as Record<string, unknown>)["security.require_mfa_for_vault"],
      );
      approvalTimeout = approvalTimeoutMinutes(s.settings as Record<string, unknown>);
    } catch {
      notice = { kind: "error", text: "Security settings could not be read. What is shown may not be what is saved. Reload this page before changing anything." };
    }
    await loadSessions();
    await loadGrants();
    try {
      void loadContainment();
      [credentials, findings, health] = await Promise.all([
        api.securityCredentials(), api.securityFindings(), api.securityHealth(),
      ]);
      findingsRead = "read";
    } catch {
      findingsRead = "failed";
      // Security posture stays unavailable rather than fabricating a healthy state.
    }
    try { storageHealth = await runtimeHealth(); storageRead = "read"; }
    catch { storageHealth = null; storageRead = "failed"; }
  }

  async function scanSecurity() {
    try { findings = await api.scanSecurity(); }
    catch (e) { notice = { kind: "error", text: message(e, "The local security scan did not run. Nothing was checked. Run it again.") }; }
  }

  async function checkHealth() {
    try { health = await api.checkSecurityHealth(); findings = await api.securityFindings(); }
    catch (e) { notice = { kind: "error", text: message(e, "The health check did not run. Nothing was checked. Run it again.") }; }
  }

  async function verifyCredential(provider: string) {
    try {
      const updated = await api.verifySecurityCredential(provider);
      credentials = credentials.map((row) => row.provider === provider ? updated : row);
    } catch (e) { notice = { kind: "error", text: message(e, "Replacement is not verified.") }; }
  }

  async function checkBreach() {
    try {
      findings = await api.checkPasswordBreach(breachPassword, breachOptIn);
      breachPassword = "";
    } catch (e) { notice = { kind: "error", text: message(e, "The breach list was not checked. Your password is unchanged. Check again.") }; }
  }

  async function loadSessions() {
    try {
      sessions = (await auth.listDeviceSessions()).filter((s) => !s.revoked);
      sessionsRead = "read";
    } catch {
      sessions = [];
      sessionsRead = "failed";
    }
  }

  async function changePassword() {
    if (changingPassword) return;
    changingPassword = true;
    notice = null;
    try {
      await auth.changePassword(oldPassword, newPassword);
      oldPassword = "";
      newPassword = "";
      notice = { kind: "ok", text: "Password changed. Other sessions were signed out." };
      await loadSessions();
    } catch (e) {
      notice = { kind: "error", text: message(e, "Your password was not changed. The old one still signs you in. Check both fields, then try again.") };
    } finally {
      changingPassword = false;
    }
  }

  async function revokeSession(id: string) {
    try {
      await auth.revokeDeviceSession(id);
      await loadSessions();
    } catch (e) {
      notice = { kind: "error", text: message(e, "That session was not signed out and can still use Raiker. Reload this page and choose Sign out again.") };
    }
  }

  async function signOutOthers() {
    const yes = await askConfirm({
      title: "Sign out every other device?",
      body: "Every other browser and device signed in to Raiker has to sign in again. This one stays signed in.",
      confirmLabel: "Sign out others",
      danger: true,
    });
    if (!yes) return;
    try {
      const answer = await auth.revokeOtherDeviceSessions();
      notice = { kind: "ok", text: answer.revoked === 1 ? "1 other device was signed out." : `${answer.revoked} other devices were signed out.` };
      await loadSessions();
    } catch (e) {
      notice = { kind: "error", text: message(e, "The other devices were not signed out. They may still be signed in. Try again.") };
    }
  }

  function deviceName(s: DeviceSessionView): string {
    if (s.client_hint) return s.client_hint;
    if (s.device_label) return s.device_label;
    return s.scope === "host_control" ? "Raiker tray" : "Unknown browser";
  }

  function freshError(e: unknown, fallback: string): string {
    if (e instanceof ApiError && (e.status === 401 || e.reasonCode === "fresh_mfa_required")) {
      return "That password or code was not accepted. Enter your password and a current code (or a recovery code).";
    }
    return message(e, fallback);
  }

  // BUG-358 — resetting MFA is staged: the current authenticator keeps working
  // until the new one's first code is confirmed. It needs fresh MFA to start.
  async function startReset() {
    notice = null;
    try {
      const { provisioning_uri, backup_codes } = await withFreshMfa(freshPassword, freshCode, () => auth.enrollMfa());
      enrollUri = provisioning_uri;
      backupCodes = [...backup_codes];
      mfaResetting = true;
      freshPassword = "";
      freshCode = "";
    } catch (e) {
      notice = { kind: "error", text: freshError(e, "The reset did not start. Nothing was changed. Try again.") };
    }
  }

  async function turnOffMfa() {
    const yes = await askConfirm({
      title: "Turn off two-step sign-in?",
      body: "Every other signed-in device is signed out, and remote access is suspended until you turn it on again.",
      confirmLabel: "Turn off",
      danger: true,
    });
    if (!yes) return;
    notice = null;
    try {
      await withFreshMfa(freshPassword, freshCode, () => auth.disableMfa());
      mfaEnrolled = false;
      freshPassword = "";
      freshCode = "";
      remoteRefresh += 1;
      notice = { kind: "ok", text: "Two-step sign-in is off. Other devices were signed out and remote access is suspended." };
      await loadSessions();
    } catch (e) {
      notice = { kind: "error", text: freshError(e, "Two-step sign-in was not turned off.") };
    }
  }

  function message(e: unknown, fallback: string): string {
    if (e instanceof ApiError && e.reasonCode) return `${fallback} (${e.reasonCode})`;
    return fallback;
  }

  async function saveVaultKey() {
    notice = null;
    busy = true;
    const control = getToken();
    try {
      const { token: elevated } = await auth.elevate(elevatePassword);
      setToken(elevated);
      const result = await api.setVaultKey(keyInput, mfaForVault || undefined);
      vaultState = result.state;
      keyInput = "";
      elevatePassword = "";
      mfaForVault = "";
      notice = { kind: "ok", text: "Vault key saved." };
    } catch (e) {
      const invalid = e instanceof ApiError && e.reasonCode === "connector_vault_key_invalid";
      notice = {
        kind: "error",
        text: invalid
          ? "That is not a valid vault key. Choose Generate key, or paste a 44-character key. A passphrase will not work."
          : message(e, "The vault key was not saved. The vault is unchanged. Check the key, then save it again."),
      };
    } finally {
      setToken(control);
      busy = false;
    }
  }

  async function clearVaultKey() {
    notice = null;
    busy = true;
    const control = getToken();
    try {
      const { token: elevated } = await auth.elevate(elevatePassword);
      setToken(elevated);
      const result = await api.clearVaultKey();
      vaultState = result.state;
      elevatePassword = "";
      notice = { kind: "ok", text: "Encryption key cleared. Connected services are blocked until you set a new one." };
    } catch (e) {
      notice = { kind: "error", text: message(e, "The vault key was not cleared and is still stored. Reload this page and choose Clear again.") };
    } finally {
      setToken(control);
      busy = false;
    }
  }

  async function startEnroll() {
    notice = null;
    try {
      const { provisioning_uri, backup_codes } = await auth.enrollMfa();
      enrollUri = provisioning_uri;
      backupCodes = [...backup_codes];
    } catch (e) {
      notice = { kind: "error", text: message(e, "Two-step sign-in was not set up. Sign-in still uses your password only. Try again.") };
    }
  }

  async function activate() {
    notice = null;
    try {
      await auth.activateMfa(activateCode);
      mfaEnrolled = true;
      enrollUri = null;
      activateCode = "";
      notice = {
        kind: "ok",
        text: mfaResetting
          ? "The new authenticator is active. Sessions verified with the old one were signed out."
          : "Two-step sign-in is on.",
      };
      mfaResetting = false;
      remoteRefresh += 1;
      await loadSessions();
    } catch (e) {
      notice = { kind: "error", text: message(e, "That code was not accepted. Enter the current code from your authenticator app.") };
    }
  }

  async function toggleRequireMfa() {
    const next = !requireMfaForVault;
    try {
      const current = await api.settings();
      await api.putSettings({
        ...current.settings,
        "security.require_mfa_for_vault": next,
      });
      requireMfaForVault = next;
    } catch (e) {
      notice = { kind: "error", text: message(e, "The policy was not updated. The previous one still applies. Try again.") };
    }
  }

  load();
</script>

<!--
  REM-SET-SECURITY — four sections, because these are four lifecycles.

  "How do I sign in" and "what may run without asking me" do not change
  together and are not read together, so each lifecycle has its own heading.
  The emergency pause is not here: it is the STOP switch in the context bar,
  on every screen rather than behind a settings tab.
-->
<!--
  REM-SET-SECURITY — four groups, because these are four lifecycles. QUI-L09 —
  each setting is one row; its form opens in a dialog.
-->
<!-- FIXED-1391 — the section's own name, as every other Settings section has. -->
<header class="page-heading"><h2>Security</h2></header>
{#if notice && panel === null}
  <p class="notice {notice.kind === 'ok' ? 'notice-ok' : 'notice-danger'}" role="status">{notice.text}</p>
{/if}

<section class="card" aria-labelledby="security-signin-h">
  <h2 id="security-signin-h">Signing in and devices</h2>
  <div class="setting-row">
    <h3>Password</h3>
    <span class="setting-value">Set</span>
    <button type="button" class="btn btn-sm" aria-label="Change password" onclick={() => openPanel("password")}>Change</button>
  </div>
  <div class="setting-row">
    <h3>Two-step sign-in</h3>
    <span class="setting-value">{settingsLoaded ? (mfaEnrolled ? "On" : "Off") : "Reading…"}</span>
    <button type="button" class="btn btn-sm" disabled={!settingsLoaded} aria-label={mfaEnrolled ? "Manage two-step sign-in" : "Turn on two-step sign-in"} onclick={() => openPanel("mfa")}>{mfaEnrolled ? "Manage" : "Turn on"}</button>
  </div>
  <div class="setting-row">
    <h3>Signed-in devices</h3>
    <span class="setting-value">{readValue(sessionsRead, `${sessions.length} signed in`)}</span>
    <button type="button" class="btn btn-sm" aria-label="Manage signed-in devices" onclick={() => openPanel("devices")}>Manage</button>
  </div>
</section>

{#key remoteRefresh}
  <RemoteAccessSettings onopenmfa={() => openPanel("mfa")} />
{/key}

<section class="card" aria-labelledby="security-vault-h">
  <h2 id="security-vault-h">Encryption and the vault</h2>
  <div class="setting-row" data-testid="storage-posture">
    <h3>Encryption</h3>
    <span class="setting-value">{readValue(storageRead, storageHealth?.store === "ok" ? "On" : "Unavailable")}</span>
    <button type="button" class="btn btn-sm" aria-label="Details of encryption" onclick={() => openPanel("encryption")}>Details</button>
  </div>
  <div class="setting-row">
    <h3>Vault key</h3>
    <span class="setting-value">{!settingsLoaded ? "Reading…" : vaultState === "configured_valid" ? "Set" : "Not set — you can't link accounts yet"}</span>
    <button type="button" class="btn btn-sm" disabled={!settingsLoaded} aria-label={vaultState === "configured_valid" ? "Change vault key" : "Set up vault key"} onclick={() => openPanel("vault")}>{vaultState === "configured_valid" ? "Change" : "Set up"}</button>
  </div>
  <!-- BUG-354 — the workspace key sits with the encryption it opens. -->
  <WorkspaceKeySettings {mfaEnrolled} embedded />
</section>

<section class="card" aria-labelledby="security-findings-h">
  <h2 id="security-findings-h">Findings and monitoring</h2>
  <div class="setting-row">
    <h3>Security scan</h3>
    <span class="setting-value">{readValue(findingsRead, findings.length === 0 ? "No findings" : `${findings.length} ${findings.length === 1 ? "finding" : "findings"}`)}</span>
    <button type="button" class="btn btn-sm" aria-label="Review security scan" onclick={() => openPanel("scan")}>Review</button>
  </div>
  <div class="setting-row" data-testid="capability-containment">
    <h3>Monitored capabilities</h3>
    <span class="setting-value">{readValue(containmentRead, containedCount === 0 ? "Nothing contained" : `${containedCount} contained`)}</span>
    <button type="button" class="btn btn-sm" aria-label="Manage monitored capabilities" onclick={() => openPanel("monitored")}>Manage</button>
  </div>
</section>

<section class="card" aria-labelledby="security-standing-h">
  <h2 id="security-standing-h">Approvals and standing access</h2>
  <div class="setting-row" data-testid="approval-time-limit">
    <h3 id="approval-time-limit-h">Unanswered approvals expire after</h3>
    <span class="setting-value">Nothing runs without a decision.</span>
    <select
      class="select"
      aria-labelledby="approval-time-limit-h"
      value={approvalTimeout ?? undefined}
      disabled={approvalTimeout === null || timeoutBusy}
      onchange={(event) => void saveApprovalTimeout(Number(event.currentTarget.value))}
    >
      {#each APPROVAL_TIMEOUT_CHOICES as choice (choice.minutes)}
        <option value={choice.minutes}>{choice.label}</option>
      {/each}
    </select>
  </div>
  <div class="setting-row">
    <h3>Standing approval grants</h3>
    <span class="setting-value">{readValue(grantsRead, grants.filter((grant) => !grant.revoked).length === 0 ? "None" : `${grants.filter((grant) => !grant.revoked).length} active`)}</span>
    <button type="button" class="btn btn-sm" aria-label="Manage standing approval grants" onclick={() => openPanel("grants")}>Manage</button>
  </div>
</section>

{#if panel === "password"}
  <FormDialog title="Change password" busy={changingPassword} onclose={() => (panel = null)}>
      {#if notice}
        <p class="notice {notice.kind === 'ok' ? 'notice-ok' : 'notice-danger'}" role="status">{notice.text}</p>
      {/if}
    <form class="password-form" onsubmit={(event) => { event.preventDefault(); void changePassword(); }}>
      <label>
        Current password
        <input type="password" bind:value={oldPassword} autocomplete="current-password" required />
      </label>
      <label>
        New password
        <input type="password" bind:value={newPassword} autocomplete="new-password" required />
      </label>
      <div class="actions">
        <button type="submit" class="btn btn-primary" disabled={changingPassword}>
          {changingPassword ? "Changing password…" : "Change password"}
        </button>
      </div>
    </form>
    <p class="sub">Changing your password signs out all your other devices.</p>
  </FormDialog>
{:else if panel === "mfa"}
  <FormDialog title="Two-step sign-in" busy={securityActionPending} onclose={() => (panel = null)}>
      {#if notice}
        <p class="notice {notice.kind === 'ok' ? 'notice-ok' : 'notice-danger'}" role="status">{notice.text}</p>
      {/if}
    <p class="sub">An authenticator code (TOTP) in addition to your password. Remote access needs it.</p>
    {#if backupCodes.length > 0}
        <p class="sub">
          Save these recovery codes somewhere other than this computer. Each works once,
          in place of an authenticator code — including to recover your password from
          the lock screen — and they are not shown again.
        </p>
        <ul class="backup-codes" aria-label="Recovery codes">
          {#each backupCodes as code (code)}<li><code>{code}</code></li>{/each}
        </ul>
        <button type="button" class="btn btn-soft btn-sm" disabled={securityActionPending} onclick={() => (backupCodes = [])}>I saved these codes</button>
    {/if}
    {#if enrollUri !== null}
      <p class="sub">
        {mfaResetting ? "Add this new entry to your authenticator app. The old one keeps working until you enter a code from this one:" : "Add this to your authenticator app, then enter the current code:"}
      </p>
      <code class="uri">{enrollUri}</code>
      <label>
        Verification code
        <input bind:value={activateCode} inputmode="numeric" autocomplete="one-time-code" />
      </label>
      <button type="button" class="btn btn-primary" disabled={securityActionPending || !activateCode} onclick={() => void runSecurityAction(activate)}>
        Activate
      </button>
    {:else if !mfaEnrolled}
      <button type="button" class="btn btn-soft" disabled={securityActionPending} onclick={() => void runSecurityAction(startEnroll)}>Set up two-step sign-in</button>
    {:else}
      <p class="sub">On. To reset it or turn it off, confirm it is you with your password and a current code, or a recovery code if you no longer have the authenticator.</p>
      <label>
        Password
        <input type="password" bind:value={freshPassword} autocomplete="current-password" />
      </label>
      <label>
        Authenticator or recovery code
        <input bind:value={freshCode} inputmode="numeric" autocomplete="one-time-code" />
      </label>
      <div class="actions">
        <button type="button" class="btn btn-soft" disabled={securityActionPending || !freshPassword || !freshCode} onclick={() => void runSecurityAction(startReset)}>Reset authenticator</button>
        <button type="button" class="btn btn-danger" disabled={securityActionPending || !freshPassword || !freshCode} onclick={() => void runSecurityAction(turnOffMfa)}>Turn off</button>
      </div>
    {/if}
    <label class="toggle">
      <input class="switch-input" type="checkbox" checked={requireMfaForVault} onchange={() => void runSecurityAction(toggleRequireMfa)} disabled={securityActionPending || !mfaEnrolled} />
      <span>
        Ask for a code before changing the vault key
        {#if !mfaEnrolled}<span class="sub">Set up two-step sign-in first.</span>{/if}
      </span>
    </label>
  </FormDialog>
{:else if panel === "devices"}
  <FormDialog title="Signed-in devices" onclose={() => (panel = null)}>
      {#if notice}
        <p class="notice {notice.kind === 'ok' ? 'notice-ok' : 'notice-danger'}" role="status">{notice.text}</p>
      {/if}
    {#if sessionsRead !== "read"}
      <p class="sub" role="status">{sessionsRead === "reading" ? "Reading your signed-in devices…" : "Your signed-in devices could not be read. Close this and open it again."}</p>
    {:else if sessions.length === 0}
      <p class="sub">No active sessions.</p>
    {:else}
      <ul class="sessions" aria-label="Signed-in devices">
        {#each sessions as s (s.session_id)}
          <li data-testid="device-session">
            <span class="device">
              <strong>{deviceName(s)}</strong>
              <span class="device-facts">
                {#if s.current}<span class="badge tone-ok">This device</span>{/if}
                <span class="badge">{s.origin === "remote" ? "Another device" : "This computer"}</span>
                <span class="badge">{s.mfa_verified ? "Signed in with a code" : "Password only"}</span>
              </span>
              <span class="sub small">
                {s.last_seen_at ? `Active ${relativeTime(s.last_seen_at)}` : `Signed in ${relativeTime(s.created_at)}`}
              </span>
            </span>
            {#if !s.current}
              <button type="button" class="btn btn-sm btn-danger" onclick={() => revokeSession(s.session_id)}>
                Sign out
              </button>
            {/if}
          </li>
        {/each}
      </ul>
      <p class="sub small">The browser name is what each browser reports about itself; it does not prove which device it is.</p>
      {#if sessions.some((s) => !s.current)}
        <div class="actions">
          <button type="button" class="btn btn-danger" onclick={signOutOthers}>Sign out all other devices</button>
        </div>
      {/if}
    {/if}
  </FormDialog>
{:else if panel === "encryption"}
  <FormDialog title="Encryption" onclose={() => (panel = null)}>
    {#if storageHealth === null}
      <p class="sub" role="status">{storageRead === "reading" ? "Reading how your data is stored…" : "How your data is stored could not be read. Reload this page to try again."}</p>
    {:else}
      <div class="posture-grid">
        <div>
          <span class="posture-label">Database</span>
          <strong>{storageHealth.store === "ok" ? "Encrypted" : "Unavailable"}</strong>
        </div>
        <div>
          <span class="posture-label">Key memory</span>
          <strong>
            {storageHealth.cipher_memory_security === "on"
              ? "Locked in memory"
              : "Degraded on this host"}
          </strong>
        </div>
      </div>
      <p class="sub posture-detail">
        The workspace remains encrypted at rest. Memory locking is enabled only after an isolated
        host check succeeds.{storageHealth.sqlcipher_version
          ? ` SQLCipher ${storageHealth.sqlcipher_version}.`
          : ""}
      </p>
    {/if}
  </FormDialog>
{:else if panel === "vault"}
  <FormDialog title="Vault key" {busy} onclose={() => (panel = null)}>
      {#if notice}
        <p class="notice {notice.kind === 'ok' ? 'notice-ok' : 'notice-danger'}" role="status">{notice.text}</p>
      {/if}
    <p class="sub">Encrypts the credentials of the services you connect. Without it, you can't link an account.</p>
    <label>
      Vault key
      <input
        type={revealed ? "text" : "password"}
        placeholder="44 characters, ending in ="
        bind:value={keyInput}
        autocomplete="off"
        spellcheck="false"
        aria-describedby="vault-key-format"
      />
    </label>
    <p id="vault-key-format" class="sub hint">
      A 44-character key that ends with <code>=</code>. A passphrase will not work; Generate key
      makes one.
    </p>
    <details class="technical">
      <summary>Technical details</summary>
      <p class="sub">
        It is a <strong>Fernet key</strong>: 32 random bytes, URL-safe base64. To make one yourself, run
        <code class="cmd">python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"</code>
      </p>
    </details>
    <div class="key-tools">
      <button type="button" class="btn btn-soft btn-sm" onclick={generateVaultKey}>Generate key</button>
      <button type="button" class="link" onclick={() => (revealed = !revealed)}>
        {revealed ? "Hide" : "Reveal"}
      </button>
    </div>
    <label>
      Your password
      <input type="password" bind:value={elevatePassword} autocomplete="current-password" />
    </label>
    {#if requireMfaForVault && mfaEnrolled}
      <label>
        Authentication code
        <input bind:value={mfaForVault} inputmode="numeric" autocomplete="one-time-code" />
      </label>
    {/if}
    <div class="actions">
      <button type="button" class="btn btn-primary" disabled={busy || !keyInput || !elevatePassword} onclick={saveVaultKey}>
        Save key
      </button>
      <button type="button" class="btn btn-danger" disabled={busy || !elevatePassword} onclick={clearVaultKey}>
        Clear key
      </button>
    </div>
  </FormDialog>
{:else if panel === "scan"}
  <FormDialog title="Security scan" onclose={() => (panel = null)}>
      {#if notice}
        <p class="notice {notice.kind === 'ok' ? 'notice-ok' : 'notice-danger'}" role="status">{notice.text}</p>
      {/if}
    {#if credentials.length}
      <ul>{#each credentials as credential}<li>{credential.provider} — {credential.status} <button class="link" onclick={() => verifyCredential(credential.provider)}>Verify replacement</button></li>{/each}</ul>
    {:else}<p class="sub">No verified connector credentials yet.</p>{/if}
    {#if findings.length}<ul>{#each findings as finding}<li>{finding.severity}: {finding.summary}</li>{/each}</ul>{/if}
    {#if health.length}<p class="sub">Latest health state: {health[0].state}</p>{/if}
    <div class="actions"><button class="btn btn-soft" onclick={scanSecurity}>Run local scan</button><button class="btn btn-soft" onclick={checkHealth}>Check health</button></div>
    <label>
      Password to check
      <input type="password" bind:value={breachPassword} autocomplete="off" />
    </label>
    <label class="toggle">
      <input type="checkbox" bind:checked={breachOptIn} />
      Look this password up in known breaches. Only the first five characters of its scrambled form leave this device.
    </label>
    <button type="button" class="btn btn-soft" disabled={!breachPassword || !breachOptIn} onclick={checkBreach}>
      Check this password
    </button>
  </FormDialog>
{:else if panel === "monitored"}
  <FormDialog title="Monitored capabilities" onclose={() => (panel = null)}>
      {#if notice}
        <p class="notice {notice.kind === 'ok' ? 'notice-ok' : 'notice-danger'}" role="status">{notice.text}</p>
      {/if}
    {#if containment === null}
      <p class="sub" role="status">{containmentRead === "reading" ? "Reading monitored capabilities…" : "Monitored capabilities could not be read. Choose Refresh to try again."}</p>
    {:else if containment.subjects.length === 0}
      <p class="sub">
        Nothing is contained, and nothing has failed often enough to be watched yet. Subjects
        appear here the first time one is called.
      </p>
    {:else}
      <ul class="containment">
        {#each containment.subjects as subject (subject.capability + subject.subject_id)}
          <li class:contained={subject.state !== "active"}>
            <div class="containment-copy">
              <strong>{subject.label}</strong>
              <span class="sub">{subject.capability_label} · {subject.state}</span>
              {#if subject.reason}<span class="sub">{subject.reason}</span>{/if}
              {#if subject.failure_streak > 0}
                <span class="sub">
                  {subject.failure_streak} consecutive {subject.failure_streak === 1 ? "failure" : "failures"}{
                    subject.last_failure_code ? ` (${subject.last_failure_code})` : ""
                  }
                </span>
              {/if}
            </div>
            <div class="actions">
              {#if subject.state === "active"}
                <button
                  class="btn btn-soft"
                  disabled={containmentBusy === subject.capability + ":" + subject.subject_id}
                  onclick={() => containSubject(subject, "pause")}
                >Pause</button>
                <button
                  class="btn btn-soft"
                  disabled={containmentBusy === subject.capability + ":" + subject.subject_id}
                  onclick={() => containSubject(subject, "kill")}
                >Stop</button>
              {:else}
                <button
                  class="btn btn-soft"
                  disabled={containmentBusy === subject.capability + ":" + subject.subject_id}
                  onclick={() => containSubject(subject, "resume")}
                >Resume</button>
              {/if}
            </div>
          </li>
        {/each}
      </ul>
    {/if}
    <div class="actions"><button class="btn btn-soft" onclick={loadContainment}>Refresh</button></div>
  </FormDialog>
{:else if panel === "grants"}
  <FormDialog title="Standing approval grants" busy={securityActionPending} onclose={() => (panel = null)}>
      {#if notice}
        <p class="notice {notice.kind === 'ok' ? 'notice-ok' : 'notice-danger'}" role="status">{notice.text}</p>
      {/if}
    <p class="sub">What may run without asking you each time, and how to take it back.</p>
    <div class="grant-form">
      <label>
        Action
        <input placeholder="write_file" bind:value={grantActionType} autocapitalize="off" spellcheck="false" />
      </label>
      <label>
        Where it applies
        <input placeholder="coding" bind:value={grantScope} aria-describedby="grant-scope-hint" autocapitalize="off" spellcheck="false" />
      </label>
      <label>
        Highest risk
        <select class="select" bind:value={grantRiskCeiling}>
          <option value="low">Low</option>
          <option value="medium">Medium</option>
          <option value="high">High</option>
        </select>
      </label>
      <button type="button" class="btn btn-primary" disabled={securityActionPending || !grantActionType.trim()} onclick={() => void runSecurityAction(createGrant)}>
        Create grant
      </button>
    </div>
    <p id="grant-scope-hint" class="sub small">Leave <code>*</code> to allow it everywhere.</p>
    <label class="grant-forever">
      <input class="switch-input" type="checkbox" bind:checked={grantUntilRevoked} disabled={grantRiskCeiling !== "low"} />
      <span>
        Until I revoke it
        <span class="sub">
          {grantRiskCeiling === "low"
            ? "Low risk only, for actions that stay on this computer and can be undone. Otherwise a grant lasts up to a week."
            : "Only a Low grant can last until revoked; this one lasts up to a week."}
        </span>
      </span>
    </label>
    {#if grantsRead !== "read"}
      <p class="sub" role="status">{grantsRead === "reading" ? "Reading standing grants…" : "Standing grants could not be read. Reload this page to try again."}</p>
    {:else if grants.length === 0}
      <p class="sub">No standing grants.</p>
    {:else}
      <ul class="grants">
        {#each grants as g (g.grant_id)}
          <li>
            <span class="grant-desc">
              <strong>{g.action_type}</strong>
              <span class="badge">≤ {g.risk_ceiling}</span>
              <span class="grant-scope">{grantSummary(g)}</span>
              {#if g.revoked}
                <span class="badge tone-danger">Revoked</span>
              {:else}
                <span class="sub">{g.expires_at.startsWith("9999") ? "until you revoke it" : `expires ${g.expires_at.slice(0, 10)}`} · used {g.use_count}×</span>
              {/if}
            </span>
            {#if !g.revoked}
              <button type="button" class="btn btn-danger btn-sm" disabled={securityActionPending} onclick={() => void runSecurityAction(() => revokeGrant(g.grant_id))}>
                Revoke
              </button>
            {/if}
          </li>
        {/each}
      </ul>
    {/if}
  </FormDialog>
{/if}

<style>
  .password-form { display: grid; gap: var(--space-3); }
  /* FIXED-1404 — card titles at the size every other Settings card uses; they
     were the browser's h2, larger than the section's own heading above them. */
  .card > h2 { margin: 0 0 var(--space-2); font-size: var(--text-md); font-weight: 600; }
  .page-heading { margin-bottom: var(--space-3); }
  .page-heading h2 { margin: 0; }
  /* QUI-L03 — a setting is a row: label, current value, one action. */
  .setting-row {
    display: grid;
    /* FIXED-1391 — a fixed action column, so values line up down the page
       whether a row has one button, two, or none. The width matches Remote
       access's two-button column, so values line up across every card. */
    grid-template-columns: minmax(10rem, 1fr) minmax(0, 1.4fr) 11.5rem;
    align-items: center;
    gap: var(--space-3);
    min-height: 52px;
    border-top: 1px solid var(--border);
  }
  .setting-row:first-of-type {
    border-top: none;
  }
  .setting-row > :last-child { justify-self: end; }
  .setting-row > * { min-width: 0; overflow-wrap: anywhere; }
  .setting-row h3 {
    margin: 0;
    font-size: var(--text-sm);
  }
  .setting-value {
    color: var(--text-2);
    font-size: var(--text-sm);
  }
  .technical summary {
    cursor: pointer;
    color: var(--text-2);
    font-size: var(--text-sm);
  }
  /* REM-SET-SECURITY — four cards where there was one, so they need the gap
     between them that a single card never did. */
  /* Remote access is a component of its own, so its card is matched globally. */
  section.card + :global(section.card), :global(section.card) + section.card { margin-top: var(--space-4); }

  .posture-grid {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: var(--space-2);
    margin-top: var(--space-2);
  }
  .posture-grid > div {
    display: grid;
    gap: 0.25rem;
    padding: var(--space-3);
    border: 1px solid var(--neutral-border);
    border-radius: var(--r-md);
    background: var(--sunken);
  }
  .posture-label {
    color: var(--text-2);
    font-family: var(--font-mono, monospace);
    font-size: var(--text-xs);
  }
  .posture-detail { margin-bottom: 0; }
  label {
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
    margin-top: var(--space-2);
    max-width: 26rem;
  }
  input[type="text"],
  input[type="password"],
  label input:not([type="checkbox"]) {
    padding: var(--space-2) var(--space-3);
  }
  .actions {
    display: flex;
    gap: var(--space-2);
    margin-top: var(--space-3);
  }
  .grant-form {
    display: grid;
    grid-template-columns: minmax(0, 1fr) minmax(0, 1fr) auto auto;
    gap: var(--space-2);
    margin: var(--space-2) 0 var(--space-1);
    align-items: end;
  }
  .grant-form label { margin-top: 0; font-size: var(--text-sm); }
  .grant-form input, .grant-form select { width: 100%; min-width: 0; }
  .grant-form input::placeholder { text-overflow: clip; }
  label.grant-forever, label.toggle {
    flex-direction: row;
    align-items: flex-start;
    gap: var(--space-2);
    max-width: none;
  }
  label.grant-forever input, label.toggle input { flex: none; margin-top: 0.2rem; }
  label.grant-forever .sub, label.toggle .sub { display: block; }
  ul.grants {
    list-style: none;
    padding: 0;
    margin: 0;
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
  }
  ul.grants li {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--space-3);
    flex-wrap: wrap;
  }
  .grant-desc {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    flex-wrap: wrap;
  }
  .grant-scope {
    color: var(--text-2);
    font-size: var(--text-sm);
  }
  ul.sessions {
    list-style: none;
    margin: 0;
    padding: 0;
    display: grid;
    gap: var(--space-2);
  }
  ul.sessions li {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: var(--space-3);
    padding: var(--space-2) 0;
    border-top: 1px solid var(--border);
  }
  ul.sessions li:first-child { border-top: none; }
  .device { display: grid; gap: 0.2rem; min-width: 0; }
  .device-facts { display: flex; flex-wrap: wrap; gap: var(--space-1); }
  .small { font-size: var(--text-sm); }
  .uri {
    display: block;
    word-break: break-all;
    padding: var(--space-2);
    background: var(--sunken);
    border-radius: var(--r-md);
    margin: var(--space-2) 0;
  }
  .backup-codes {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(9rem, 1fr));
    gap: var(--space-1) var(--space-3);
    margin: var(--space-2) 0;
    padding: var(--space-2) var(--space-3);
    list-style: none;
    background: var(--sunken);
    border-radius: var(--r-md);
  }
  .link {
    background: none;
    border: none;
    color: var(--accent);
    cursor: pointer;
    padding: 0;
  }
  .toggle {
    flex-direction: row;
    align-items: center;
    gap: var(--space-2);
    margin-top: var(--space-3);
    max-width: none;
  }
  .sub {
    color: var(--text-2);
  }
  .hint {
    font-size: var(--text-sm);
    margin: var(--space-2) 0 0;
    max-width: 34rem;
  }
  .hint code {
    font-family: var(--font-mono, monospace);
    font-size: var(--text-sm);
    background: var(--sunken);
    padding: 0.05rem 0.3rem;
    border-radius: 4px;
  }
  .technical code.cmd {
    display: block;
    margin-top: var(--space-2);
    padding: var(--space-2);
    word-break: break-all;
    white-space: pre-wrap;
  }
  .key-tools {
    display: flex;
    align-items: center;
    gap: var(--space-3);
    margin-top: var(--space-2);
  }
  ul.containment {
    list-style: none;
    margin: var(--space-3) 0 0;
    padding: 0;
    display: grid;
    gap: var(--space-2);
  }
  ul.containment li {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: var(--space-3);
    padding: var(--space-3);
    border: 1px solid var(--neutral-border);
    border-radius: var(--r-md);
    background: var(--surface);
  }
  ul.containment li.contained {
    border-color: var(--warn-border);
    background: var(--warn-soft);
  }
  .containment-copy {
    display: grid;
    gap: 0.1rem;
    min-width: 0;
  }
  .grant-forever {
    display: flex;
    gap: 0.5rem;
    align-items: flex-start;
    margin-block: 0.5rem 0.75rem;
  }
  .grant-forever .sub {
    display: block;
  }
  /* A phone: the value sits under its name, the button stays beside them. */
  @media (max-width: 47.9rem) {
    .setting-row { grid-template-columns: minmax(0, 1fr) auto; row-gap: 2px; padding: var(--space-2) 0; }
    .setting-row > :last-child:not(.setting-value) { grid-column: 2; grid-row: 1 / span 2; }
    .setting-row > .setting-value { grid-column: 1; }
  }
</style>
