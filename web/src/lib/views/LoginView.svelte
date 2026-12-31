<script lang="ts">
  import { pageHeight } from "../keyboardRoom";
  import { importMoveFile, moveProblem } from "../move";
  import { onDestroy, onMount, tick } from "svelte";
  import { auth, createInstance, health, ApiError } from "../api";
  import FixCommands from "../components/FixCommands.svelte";
  import { unreachableFixCommands } from "../fixCommands";
  import { isRemoteHost } from "../remoteAccess";
  import type { RecoveryRestored } from "../generated/apiContract";
  import { localTime } from "../format";
  import Icon from "../components/Icon.svelte";
  import Logo from "../components/Logo.svelte";
  import ThemeToggle from "../components/ThemeToggle.svelte";
  import LockScreenRecovery from "../components/LockScreenRecovery.svelte";

  // The lock screen. Guards the whole dashboard: nothing mounts until a full
  // control session exists AND the runtime bootstrap verifies (App.svelte).
  // Password -> (optional) MFA -> authenticated -> runtime verification.
  type RuntimeState = "locked" | "verifying" | "verification_failed";

  let {
    onAuthenticated,
    runtimeState = "locked",
    restoring = false,
    startupGraceMs = 45_000,
  }: {
    onAuthenticated: (principalId: string) => void;
    runtimeState?: RuntimeState;
    /** A kept session is being looked for, so there is nothing to fill in yet. */
    restoring?: boolean;
    /** How long a refused health probe counts as "starting" before it is a failure. */
    startupGraceMs?: number;
  } = $props();

  let mode = $state<"login" | "register" | "recovery" | "recovery-complete" | "move">("login");
  // RU-17 — first run's *I have a backup*: a move file from another machine.
  let moveFile = $state<File | null>(null);
  let movePassphrase = $state("");
  let moved = $state<string | null>(null);
  let step = $state<"credentials" | "mfa">("credentials");
  let username = $state("");
  let password = $state("");
  let confirmPassword = $state("");
  let mfaCode = $state("");
  let ticket = $state("");
  let recoveryCode = $state("");
  let bootstrapAllowed = $state(false);
  // BUG-359 — the lock screen reached through Remote access is on another
  // device, so "On this computer" was wrong there. The page's own address is
  // the honest signal: a loopback host is this computer, anything else is not.
  const signingInRemotely = isRemoteHost(typeof window === "undefined" ? "" : window.location.hostname);
  let error = $state<string | null>(null);
  // Set once a recovery has changed the password, so the unlock form it returns
  // to says so rather than looking like nothing happened.
  let recovered = $state(false);
  let busy = $state(false);
  let showPassword = $state(false);
  let instanceSetup = $state(false);
  let instanceName = $state("");

  // Privacy-safe pre-auth reachability: /api/health names whether the server
  // answers and whether its encrypted store opens, and nothing else.
  // null = probe not resolved yet — no state message is shown until real data
  // supports one.
  let runtimeReachable = $state<boolean | null>(null);
  // BUG-86 — the store is a separate fact from reachability. A reachable server
  // whose store will not open is why sign-in fails, so the strip and the error
  // are both driven from this one value instead of contradicting each other.
  let storeState = $state<"ok" | "unavailable" | null>(null);
  let storeDetail = $state<string | null>(null);
  // BUG-323 — why the store will not open, so the lock screen can offer a
  // backup when one can fix it: this key does not open the database, or a
  // newer Raiker shaped it. A missing key is not one — every backup needs it.
  let storeReason = $state<string | null>(null);
  const RESTORABLE = new Set(["store_unreadable", "store_schema_newer"]);
  // Kept here, not in the recovery panel: once the store opens the panel
  // leaves with the error it belonged to, and the owner still needs to read
  // where the old database went.
  let restoredFrom = $state<RecoveryRestored | null>(null);
  function afterRestore(restored: RecoveryRestored) {
    restoredFrom = restored;
    void probeRuntime();
  }

  const isRegister = $derived(mode === "register");
  const isFirstRun = $derived(bootstrapAllowed && mode === "login" && !instanceSetup);
  // First run has no account yet, so the primary CTA must create one, not log in.
  // Label, submit handler, confirm-password field, and autocomplete all follow
  // this combined intent so the copy and the action never disagree (FIX-01).
  const registerIntent = $derived(isRegister || isFirstRun);
  const isVerifying = $derived(runtimeState === "verifying");
  // A store that will not open cannot answer any credential, so the form is
  // disabled rather than left to fail on every attempt for a reason that has
  // nothing to do with what was typed (BUG-86).
  const formDisabled = $derived(busy || isVerifying || storeState === "unavailable");

  // State-aware Raiker message. Every branch is backed by real data: the
  // health probe, the post-auth verification result, or the visible register
  // state (local-account creation is always supported by the backend). Task/
  // approval activity has no privacy-safe pre-auth source, so no "working" or
  // "attention" claims are made here.
  const hero = $derived.by(() => {
    if (storeState === "unavailable") {
      // BUG-323 — said for the reason the server gave, so the line beside the
      // backups does not blame the machine for a file or a newer version.
      const sub =
        storeReason === "store_schema_newer"
          ? "Nothing is wrong with your password — a newer version of Raiker last opened this workspace."
          : storeReason === "store_unreadable"
            ? "Nothing is wrong with your password — this workspace key does not open the database, or part of it is damaged."
            : storeReason === "store_text_search_unavailable"
              ? "Nothing is wrong with your password or your data — this install is missing the full-text search Raiker needs. Reinstall Raiker."
              : "Nothing is wrong with your password — the workspace database will not open on this machine.";
      return { title: "I cannot open my encrypted store.", sub };
    }
    if (runtimeState === "verification_failed" || runtimeReachable === false) {
      return {
        title: "I cannot reach Raiker.",
        sub: "Start the local Raiker server, then try again.",
      };
    }
    if (starting) {
      return { title: "Raiker is starting.", sub: "Waiting for the local server to answer. This page carries on by itself." };
    }
    if (restoring) return null;
    if (registerIntent) return { title: "Hello! I am Raiker.", sub: "Nice to meet you." };
    if (runtimeReachable === true) {
      return { title: "I am ready when you are.", sub: "Unlock me to get started." };
    }
    return null;
  });

  /**
   * Keep the field being typed in above a phone's keyboard. Only the form
   * scrolls on this page, so the browser cannot move the field up by itself:
   * give the form room to scroll past the keyboard, then bring the field in.
   */
  let layout = $state<HTMLElement | null>(null);
  let keyboard = $state(0);
  function aboveKeyboard() {
    const covered = pageHeight() - (window.visualViewport?.height ?? pageHeight());
    keyboard = covered > 120 ? covered : 0;
    if (keyboard === 0) return;
    void tick().then(() => {
      const field = document.activeElement;
      if (field instanceof HTMLInputElement && layout?.contains(field)) field.scrollIntoView({ block: "center" });
    });
  }
  onMount(() => {
    const view = window.visualViewport;
    view?.addEventListener("resize", aboveKeyboard);
    return () => view?.removeEventListener("resize", aboveKeyboard);
  });

  onMount(() => {
    void probeRuntime();
    void loadBootstrapStatus();
  });

  async function loadBootstrapStatus() {
    try {
      bootstrapAllowed = (await auth.bootstrapStatus()).can_register;
    } catch {
      bootstrapAllowed = false;
    }
  }

  // 2026-12-13 — a server that is still starting is not a failure. The first
  // probe can land before the local host is listening (a cold start, a
  // migration, a model warming up), so a refused probe is retried quietly for
  // startupGraceMs and the screen says "starting" until then. Only when the
  // whole window passes does it say it cannot reach Raiker.
  const PROBE_INTERVAL_MS = 2_000;
  let starting = $state(false);
  let probeAttempts = $state(0);
  let probeError = $state("");
  let failedAt = $state<string | null>(null);
  let firstFailureAt: number | null = null;
  let retryTimer: ReturnType<typeof setTimeout> | null = null;
  let copied = $state(false);

  function failureDetails(): string {
    return [
      "Raiker could not be reached from this page.",
      `Address: ${typeof location !== "undefined" ? location.origin : "unknown"}/api/health`,
      `Attempts: ${probeAttempts} over ${Math.round(startupGraceMs / 1000)} seconds`,
      `Last error: ${probeError || "no answer"}`,
      `Gave up at: ${failedAt ?? "unknown"}`,
      `Browser: ${typeof navigator !== "undefined" ? navigator.userAgent : "unknown"}`,
    ].join("\n");
  }

  async function copyFailureDetails() {
    try {
      await navigator.clipboard.writeText(failureDetails());
      copied = true;
      setTimeout(() => (copied = false), 2000);
    } catch {
      copied = false;
    }
  }

  function retryNow() {
    if (retryTimer !== null) clearTimeout(retryTimer);
    retryTimer = null;
    firstFailureAt = null;
    probeAttempts = 0;
    runtimeReachable = null;
    void probeRuntime();
  }

  onDestroy(() => {
    if (retryTimer !== null) clearTimeout(retryTimer);
  });

  async function probeRuntime() {
    probeAttempts += 1;
    try {
      const view = await health();
      starting = false;
      firstFailureAt = null;
      runtimeReachable = true;
      storeState = view.store === "unavailable" ? "unavailable" : "ok";
      storeDetail = view.store === "unavailable" ? (view.detail ?? null) : null;
      storeReason = view.store === "unavailable" ? (view.reason ?? null) : null;
    } catch (cause) {
      probeError = cause instanceof Error ? cause.message : String(cause);
      storeState = null;
      storeDetail = null;
      storeReason = null;
      const now = Date.now();
      firstFailureAt ??= now;
      if (now - firstFailureAt < startupGraceMs) {
        starting = true;
        runtimeReachable = null;
        retryTimer = setTimeout(() => void probeRuntime(), PROBE_INTERVAL_MS);
        return;
      }
      starting = false;
      failedAt = localTime(new Date(now));
      runtimeReachable = false;
    }
  }

  // One re-probe per entry into the failed state. Plain, not $state: the effect
  // below writes storeState, so a reactive guard would re-enter itself.
  let reprobedAfterFailure = false;

  // Move focus with the state so keyboard/screen-reader users follow the flow.
  $effect(() => {
    if (runtimeState === "verification_failed" && !reprobedAfterFailure) {
      // The mount-time answer predates the failure, and a store that stopped
      // opening is the likeliest cause of it (BUG-86).
      reprobedAfterFailure = true;
      void probeRuntime();
    }
    if (runtimeState === "verifying") {
      void tick().then(() => document.getElementById("runtime-verify")?.focus());
    } else if (storeState === "unavailable") {
      void tick().then(() => document.getElementById("store-unavailable")?.focus());
    } else if (runtimeState === "verification_failed") {
      void tick().then(() => document.getElementById("runtime-failed")?.focus());
    }
  });

  function messageFor(e: unknown): string {
    if (e instanceof ApiError) {
      // BUG-265 — registration refused because this instance already has its
      // owner is not an authentication failure, and saying so sent an owner
      // hunting for a wrong password. The genericness below exists to avoid
      // confirming whether a *username* exists during sign-in; it was never
      // meant to cover a policy answer the server states plainly.
      if (registerIntent && e.status === 409) {
        return "This Raiker already has its owner. Unlock it below, or create a separate instance for another person.";
      }
      // BUG-358 — answers about the host, not the account, said plainly so an
      // owner at another device knows a password will not help.
      if (e.reasonCode === "remote_access_suspended") {
        return "Remote access is suspended because two-step sign-in is off. Turn it on, on the computer Raiker runs on.";
      }
      if (e.reasonCode === "remote_access_disabled") {
        return "Remote access to this Raiker is turned off. Turn it on, on the computer Raiker runs on.";
      }
      if (e.reasonCode === "remote_https_required") {
        return "Raiker answers other devices only over HTTPS. Open it at its https:// address.";
      }
      if (e.status === 429) {
        return "Too many attempts in the last minute. Wait a minute, then try again.";
      }
      // A host fault is not a wrong password: say which it is.
      if (e.status >= 500) {
        return "Raiker could not finish signing you in because of a problem on the computer it runs on. Your password was not the problem. Try again shortly, or check Raiker on that computer.";
      }
      // Generic by design: never confirm whether the username exists.
      return e.message.includes("Request failed") ? "Sign-in failed. Check the username and password, then try again." : e.message;
    }
    // No answer at all (a network error, the host stopped): nothing was
    // checked, so the password is not in question.
    if (e instanceof TypeError) {
      return "Raiker could not be reached. Check that it is running on its computer and that this device can reach it, then try again.";
    }
    return "Sign-in failed. Check the username and password, then try again.";
  }

  async function switchMode() {
    mode = mode === "login" ? "register" : "login";
    step = "credentials";
    error = null;
    password = "";
    confirmPassword = "";
    mfaCode = "";
    showPassword = false;
    await tick();
    document.getElementById("username")?.focus();
  }

  async function beginRecovery(event: Event) {
    event.preventDefault();
    error = null;
    busy = true;
    try {
      ticket = (await auth.beginPasswordRecovery(username)).ticket;
      mode = "recovery-complete";
      await tick();
      document.getElementById("recovery-code")?.focus();
    } catch {
      error = "Password recovery could not be started.";
    } finally {
      busy = false;
    }
  }

  async function completeRecovery(event: Event) {
    event.preventDefault();
    error = null;
    busy = true;
    try {
      await auth.completePasswordRecovery(ticket, recoveryCode, password);
      recovered = true;
      mode = "login";
      password = "";
      recoveryCode = "";
      await tick();
      document.getElementById("password")?.focus();
    } catch (cause) {
      error = cause instanceof ApiError && cause.status >= 400 && cause.status < 500
        ? "Password recovery failed. Check the recovery code, then try again."
        : "The password reset could not be confirmed. Try unlocking with the new password before requesting another reset.";
    } finally {
      busy = false;
    }
  }

  async function openMoveFile(event: SubmitEvent) {
    event.preventDefault();
    if (!moveFile || movePassphrase.length === 0) return;
    busy = true;
    error = null;
    try {
      const result = await importMoveFile(moveFile, movePassphrase);
      const sessions = result.counts.sessions ?? 0;
      const what = sessions > 0 ? `your account, ${sessions} conversation${sessions === 1 ? "" : "s"} and your settings` : "your account and settings";
      moved = `Moved in ${what}. Unlock with the account from the other machine, then reconnect your providers in Models.`;
      bootstrapAllowed = false;
      mode = "login";
    } catch (e) {
      if (e instanceof ApiError && e.status >= 400 && e.status < 500 && e.status !== 408) {
        error = moveProblem(e);
      } else {
        error = "The move could not be confirmed. Your file is still selected. Check whether you can unlock Raiker before importing it again.";
        await loadBootstrapStatus();
      }
    } finally {
      busy = false;
      movePassphrase = "";
    }
  }

  async function submitCredentials(event: Event) {
    event.preventDefault();
    error = null;
    // Client-side convenience only — the server remains authoritative.
    if (registerIntent && password !== confirmPassword) {
      error = "Passwords do not match.";
      return;
    }
    busy = true;
    try {
      const result = registerIntent
        ? await auth.register(username, password)
        : await auth.login(username, password);
      if (result.stage === "mfa_required") {
        ticket = result.ticket ?? "";
        step = "mfa";
        busy = false; // before focus: a disabled input cannot receive it
        await tick();
        document.getElementById("mfa-code")?.focus();
      } else {
        onAuthenticated(result.principal_id);
      }
    } catch (e) {
      error = messageFor(e);
      // BUG-265 — the answer that refused this also settles whether registering
      // was ever possible. Re-reading it puts the screen back into the state it
      // should have been in, instead of leaving a form up that cannot succeed.
      if (e instanceof ApiError && e.status === 409 && registerIntent) {
        await loadBootstrapStatus();
        mode = "login";
        password = "";
        confirmPassword = "";
      }
    } finally {
      busy = false;
    }
  }

  async function submitMfa(event: Event) {
    event.preventDefault();
    error = null;
    busy = true;
    try {
      const result = await auth.verifyMfa(ticket, mfaCode);
      onAuthenticated(result.principal_id);
    } catch (e) {
      if (e instanceof ApiError && e.status === 429) error = messageFor(e);
      else if (e instanceof ApiError && [400, 401, 403, 422].includes(e.status)) {
        error = "The authentication code could not be verified. Check the code or return to unlock and start again.";
      } else {
        error = "Raiker could not verify the code right now. Try again when the host is reachable.";
      }
    } finally {
      busy = false;
    }
  }

  async function returnToUnlock() {
    mode = "login";
    step = "credentials";
    error = null;
    password = "";
    recoveryCode = "";
    mfaCode = "";
    ticket = "";
    moveFile = null;
    movePassphrase = "";
    await tick();
    document.getElementById("password")?.focus();
  }

  async function createUserInstance() {
    if (!instanceName.trim() || password !== confirmPassword) {
      error = password !== confirmPassword ? "Passwords do not match." : null;
      return;
    }
    busy = true;
    error = null;
    try {
      const instance = await createInstance(instanceName.trim(), username, password);
      const opened = window.open(instance.url, "_blank", "noopener");
      if (opened === null) window.location.assign(instance.url);
    } catch (e) {
      error = e instanceof ApiError && e.status === 409
        ? "That instance name is already in use on this device."
        : "The user account was not created. Nothing was set up on this device. Check the name and password, then try again.";
    } finally {
      busy = false;
    }
  }
</script>

<div class="lock-screen">
  <header class="lock-header">
    <span class="brand">
      <Logo size={28} label="" />
      <span>raiker</span>
    </span>
    <ThemeToggle />
  </header>

  <main id="main" class="lock-layout" bind:this={layout} style:padding-bottom={keyboard > 0 ? `${keyboard}px` : undefined} onfocusin={aboveKeyboard} aria-busy={isVerifying || restoring} tabindex="-1">
    <section class="hero">
      <!-- QUI-V03 / QUI-V04 — the Raiker Raven stands on its own. -->
      <div class="core">
        <Logo size={168} />
      </div>
      <div class="hero-message" aria-live="polite">
        {#if hero}
          <h2 class="hero-title">{hero.title}</h2>
          <p class="hero-sub">{hero.sub}</p>
        {/if}
        {#if runtimeReachable === false && runtimeState !== "verification_failed"}
          <!-- 2026-12-13 — a failure says what happened, shows the evidence,
               and offers the next step, instead of one line and a dead end. -->
          <div class="unreachable" data-testid="unreachable">
            <details>
              <summary>Details</summary>
              <pre>{failureDetails()}</pre>
            </details>
            <FixCommands commands={unreachableFixCommands(location.origin)} />
            <p class="unreachable-help">
              If Raiker runs as a service, its host log says why it stopped. If you started it in a terminal, the error is printed there.
            </p>
            <div class="unreachable-actions">
              <button type="button" class="btn btn-primary btn-sm" onclick={retryNow}>Try again</button>
              <button type="button" class="btn btn-ghost btn-sm" onclick={() => void copyFailureDetails()}>{copied ? "Copied" : "Copy details"}</button>
            </div>
          </div>
        {/if}
      </div>
    </section>

    {#if restoring}
      <div class="verify" role="status" id="runtime-verify" tabindex="-1">
        <span class="spinner" aria-hidden="true"></span>
        Checking Raiker…
      </div>
    {:else}
    <section class="panel" aria-labelledby="unlock-title">
      {#if isVerifying}
        <div class="verify" role="status" id="runtime-verify" tabindex="-1">
          <span class="spinner" aria-hidden="true"></span>
          Checking Raiker…
        </div>
      {/if}
      {#if storeState === "unavailable"}
        <!-- BUG-86 — when the store is what failed, say so. Telling an owner
             that verification failed, next to a strip calling the runtime
             operational, describes neither the cause nor the remedy. -->
        <p class="error" role="alert" id="store-unavailable" tabindex="-1">
          Raiker's encrypted store could not be opened, so the workspace stays
          locked. {storeDetail ?? "The workspace database will not open on this machine."}
        </p>
        {#if storeReason && RESTORABLE.has(storeReason)}
          <LockScreenRecovery onRestored={afterRestore} />
        {/if}
      {:else if restoredFrom}
        <p class="recovered restored-notice" role="status" data-testid="lock-restored">
          Restored from a backup — sign in to continue. The database that would not open is kept in
          <code>{restoredFrom.quarantine}</code>.
        </p>
        {#if restoredFrom.deletions_checked === false}
          <p class="notice restored-notice" role="status" data-testid="lock-restored-unchecked">
            That database could not be read to check for recent deletions. Something you deleted
            after the backup may be back, so look for it once you sign in.
          </p>
        {/if}
      {:else if runtimeState === "verification_failed"}
        <p class="error" role="alert" id="runtime-failed" tabindex="-1">
          Raiker could not be checked, so the workspace stays locked. Trying again…
        </p>
      {/if}

      {#if instanceSetup}
        <h1 id="unlock-title">Another instance</h1>
        <p class="intro">
          A separate Raiker with its own workspace, models and memory. Nothing is
          shared with the instance you are unlocking, and it opens in its own tab.
        </p>
        <form onsubmit={(event) => { event.preventDefault(); void createUserInstance(); }}>
          <label for="instance-name">Instance name</label>
          <div class="field"><span class="field-icon" aria-hidden="true"><Icon name="projects" size="md" /></span><input id="instance-name" bind:value={instanceName} placeholder="for example, alex" pattern={"[a-z0-9][a-z0-9-]{0,62}"} required disabled={busy} /></div>
          <label for="username">Username</label>
          <div class="field"><span class="field-icon" aria-hidden="true"><Icon name="user" size="md" /></span><input id="username" bind:value={username} autocomplete="username" required disabled={busy} /></div>
          <label for="password">Password</label>
          <div class="field"><span class="field-icon" aria-hidden="true"><Icon name="lock" size="md" /></span><input id="password" type="password" bind:value={password} autocomplete="new-password" required disabled={busy} /></div>
          <label for="confirm-password">Confirm password</label>
          <div class="field"><span class="field-icon" aria-hidden="true"><Icon name="lock" size="md" /></span><input id="confirm-password" type="password" bind:value={confirmPassword} autocomplete="new-password" required disabled={busy} /></div>
          {#if error}<p class="error" role="alert">{error}</p>{/if}
          <button type="submit" class="btn btn-primary submit" disabled={busy || !instanceName.trim() || !username || !password || !confirmPassword}>{busy ? "Creating…" : "Create account and open Raiker"}</button>
        </form>
        <button type="button" class="secondary" onclick={() => { instanceSetup = false; error = null; }} disabled={busy}>Return to login</button>
      {:else if mode === "recovery"}
        <h1 id="unlock-title">Recover password</h1>
        <p class="intro">Enter your username to begin local recovery.</p>
        <form onsubmit={beginRecovery}>
          <label for="username">Username</label>
          <div class="field"><span class="field-icon" aria-hidden="true"><Icon name="user" size="md" /></span><input id="username" bind:value={username} autocomplete="username" required disabled={formDisabled} /></div>
          {#if error}<p class="error" role="alert">{error}</p>{/if}
          <button type="submit" class="btn btn-primary submit" disabled={formDisabled} aria-busy={busy}>{busy ? "Starting…" : "Begin recovery"}</button>
        </form>
        <button type="button" class="secondary" onclick={() => { mode = "login"; error = null; }} disabled={formDisabled}>Return to unlock</button>
      {:else if mode === "recovery-complete"}
        <h1 id="unlock-title">Verify recovery</h1>
        <p class="intro">An existing authenticator code or one-time backup recovery code is required. Then choose a new password.</p>
        <form onsubmit={completeRecovery}>
          <label for="recovery-code">Recovery verification code</label>
          <div class="field"><span class="field-icon" aria-hidden="true"><Icon name="lock" size="md" /></span><input id="recovery-code" bind:value={recoveryCode} autocomplete="one-time-code" required disabled={formDisabled} /></div>
          <label for="password">New password</label>
          <div class="field"><span class="field-icon" aria-hidden="true"><Icon name="lock" size="md" /></span><input id="password" type="password" bind:value={password} autocomplete="new-password" required disabled={formDisabled} /></div>
          {#if error}<p class="error" role="alert">{error}</p>{/if}
          <button type="submit" class="btn btn-primary submit" disabled={formDisabled} aria-busy={busy}>{busy ? "Updating…" : "Reset password"}</button>
        </form>
        <button type="button" class="secondary" onclick={returnToUnlock} disabled={formDisabled}>Return to unlock</button>
      {:else if mode === "move"}
        <h1 id="unlock-title">Open a move file</h1>
        <p class="intro">Choose the <code>.raikermove</code> file you made on the other machine and enter its passphrase. Your account comes with it; provider keys do not.</p>
        <form onsubmit={openMoveFile} data-testid="move-import-form">
          <label for="move-file">Move file</label>
          <input id="move-file" type="file" accept=".raikermove" required disabled={formDisabled}
            onchange={(e) => (moveFile = (e.currentTarget as HTMLInputElement).files?.[0] ?? null)} />
          <label for="move-passphrase">Passphrase</label>
          <div class="field"><span class="field-icon" aria-hidden="true"><Icon name="lock" size="md" /></span><input id="move-passphrase" type="password" bind:value={movePassphrase} autocomplete="off" required disabled={formDisabled} /></div>
          {#if error}<p class="error" role="alert">{error}</p>{/if}
          <button type="submit" class="btn btn-primary submit" disabled={formDisabled || !moveFile || movePassphrase.length === 0} aria-busy={busy}>{busy ? "Opening…" : "Open and move in"}</button>
        </form>
        <button type="button" class="secondary" onclick={returnToUnlock} disabled={formDisabled}>Back to unlock</button>
      {:else if step === "credentials"}
        <h1 id="unlock-title">{isFirstRun ? "Welcome to Raiker" : isRegister ? "Create a User Account" : "Unlock Raiker"}</h1>
        <p class="intro">
          {isFirstRun
            ? "Create a User Account to get started."
            : isRegister
            ? "Set up your Raiker account on this device."
            : "Sign in to open your workspace."}
        </p>
        <!-- BUG-341 — a sign-in form and a registration form are different
             forms, so the switch (bootstrap status answering, or "Create a User
             Account") draws the new one whole. Growing the sign-in form a second
             password field in place is what Chromium reported as a password form
             without a username field; the same final form drawn at once is not. -->
        {#key registerIntent}
        <form onsubmit={submitCredentials} aria-describedby="privacy-note">
          <label for="username">Username</label>
          <div class="field">
            <span class="field-icon" aria-hidden="true"><Icon name="user" size="md" /></span>
            <input
              id="username"
              bind:value={username}
              placeholder="Enter your username"
              autocomplete="username"
              required
              disabled={formDisabled}
            />
          </div>

          <label for="password">Password</label>
          <div class="field">
            <span class="field-icon" aria-hidden="true"><Icon name="lock" size="md" /></span>
            <input
              id="password"
              type={showPassword ? "text" : "password"}
              bind:value={password}
              placeholder="Enter your password"
              autocomplete={registerIntent ? "new-password" : "current-password"}
              required
              disabled={formDisabled}
            />
            <button
              type="button"
              class="eye-toggle"
              aria-label={showPassword ? "Hide password" : "Show password"}
              aria-pressed={showPassword}
              onclick={() => (showPassword = !showPassword)}
              disabled={formDisabled}
            >
              <Icon name={showPassword ? "eye-off" : "eye"} size="md" />
            </button>
          </div>

          {#if registerIntent}
            <label for="confirm-password">Confirm password</label>
            <div class="field">
              <span class="field-icon" aria-hidden="true"><Icon name="lock" size="md" /></span>
              <input
                id="confirm-password"
                type="password"
                bind:value={confirmPassword}
                placeholder="Re-enter your password"
                autocomplete="new-password"
                required
                disabled={formDisabled}
              />
            </div>
          {/if}

          {#if error}<p class="error" role="alert">{error}</p>{/if}
          {#if recovered && !error}<p class="recovered" role="status">Your password was changed. Unlock with the new one.</p>{/if}
          {#if moved && !error}<p class="recovered" role="status" data-testid="move-imported">{moved}</p>{/if}
          <button type="submit" class="btn btn-primary submit" disabled={formDisabled} aria-busy={busy}>
            {busy ? (registerIntent ? "Creating…" : "Unlocking…") : registerIntent ? "Create a User Account" : "Unlock Raiker"}
          </button>
        </form>
        {/key}

        <!-- On first run there is no account yet, so account-switching, recovery,
             and secondary instance-creation controls have nothing to act on and
             are hidden — the primary CTA above already creates the account. -->
        {#if isFirstRun}
          <div class="divider" aria-hidden="true"><span>or</span></div>
          <button type="button" class="secondary" onclick={() => { mode = "move"; error = null; }} disabled={formDisabled} data-testid="move-import-open">
            <Icon name="projects" size="md" />
            I have a backup
          </button>
        {/if}
        {#if signingInRemotely && !isRegister}
          <!-- The host refuses recovery and other instances from another device. -->
          <p class="instance-note recovery-note" data-testid="remote-recovery-note">
            Forgot your password? Reset it on the computer Raiker runs on.
          </p>
        {:else if !isFirstRun}
          <div class="divider" aria-hidden="true"><span>or</span></div>

          {#if bootstrapAllowed || isRegister}
            <button type="button" class="secondary" onclick={switchMode} disabled={formDisabled}>
              <Icon name={isRegister ? "user" : "user-plus"} size="md" />
              {isRegister ? "Return to unlock" : "Create a User Account"}
            </button>
          {/if}

          {#if !isRegister}
            <button type="button" class="secondary" onclick={() => { mode = "recovery"; error = null; }} disabled={formDisabled}>
              Forgot password?
            </button>
          {/if}

          <!-- REM-LAUNCH-02 — a separate instance is a different thing from a
               user account, and this button said the second while doing the
               first. It sat at the same weight as "Forgot password?" beneath
               the unlock form, labelled exactly as the register control above
               it is, so the only way to learn that pressing it opens a *new
               workspace with its own database in a new tab* was to press it.
               Named for what it does, with the isolation stated where the
               decision is made rather than after it. -->
          {#if !bootstrapAllowed && !isRegister}
            <div class="instance-option">
              <button type="button" class="secondary instance-button" onclick={() => { instanceSetup = true; error = null; }} disabled={formDisabled}>
                <Icon name="projects" size="md" />
                Use or create another instance
              </button>
              <p class="instance-note">
                A separate instance has its own workspace, models and memory.
                Nothing is shared with this one, and it opens in its own tab.
              </p>
            </div>
          {/if}
        {/if}

        <div id="privacy-note" class="privacy">
          <span class="privacy-icon" aria-hidden="true"><Icon name="info" size="md" /></span>
          <div>
            {#if signingInRemotely}
              <strong>From another device</strong>
              <p>You are signing in to Raiker on another computer. Your credentials and session remain on that Raiker instance.</p>
            {:else}
              <strong>On this computer</strong>
              <p>Your credentials and session remain on this Raiker instance.</p>
            {/if}
          </div>
        </div>
      {:else}
        <h1 id="unlock-title">Multi-factor verification</h1>
        <p class="intro">Enter the 6-digit code from your authenticator app.</p>
        <form onsubmit={submitMfa}>
          <label for="mfa-code">Authentication code</label>
          <div class="field">
            <span class="field-icon" aria-hidden="true"><Icon name="lock" size="md" /></span>
            <input
              id="mfa-code"
              bind:value={mfaCode}
              inputmode="numeric"
              autocomplete="one-time-code"
              required
              disabled={formDisabled}
            />
          </div>
          {#if error}<p class="error" role="alert">{error}</p>{/if}
          <button type="submit" class="btn btn-primary submit" disabled={formDisabled} aria-busy={busy}>
            {busy ? "Verifying…" : "Verify"}
          </button>
        </form>
        <button type="button" class="secondary" onclick={returnToUnlock} disabled={formDisabled}>Return to unlock</button>
      {/if}
    </section>
    {/if}
  </main>

  <!-- Status bar: only items backed by real, privacy-safe pre-auth data. The
       health probe is the sole such source; checkpoint/schedule facts are not
       exposed before authentication, so they are deliberately absent. -->
  <footer class="status-bar">
    <div class="status-item">
      <span
        class="status-dot"
        class:ok={runtimeReachable === true && storeState === "ok"}
        class:bad={runtimeReachable === false || storeState === "unavailable"}
        aria-hidden="true"
      ></span>
      <div class="status-text">
        <span class="status-label">System status</span>
        <span class="status-value">
          {runtimeReachable === false
            ? "Runtime unreachable"
            : storeState === "unavailable"
              ? "Encrypted store unavailable"
              : runtimeReachable === true
                ? "Runtime operational"
                : starting
                  ? "Starting…"
                  : "Checking…"}
        </span>
      </div>
    </div>
  </footer>
</div>

<style>
  .lock-screen {
    /* The visible height, not the screen's: on a phone or tablet 100vh also
       counts what lies behind the system's bars, which pushed the status bar
       off the bottom. The header and status stay put; the form scrolls. */
    height: 100vh;
    height: 100dvh;
    display: flex;
    flex-direction: column;
    /* Flat canvas: the raven is the one figure on this screen, and a glow
       behind it was decoration (QUI-V03). */
    background: var(--bg);
    color: var(--text-1);
    --edge: clamp(1rem, 3vw, 2rem);
    padding: var(--edge);
  }
  .lock-header {
    display: flex;
    align-items: center;
    justify-content: space-between;
  }
  .brand {
    display: inline-flex;
    align-items: center;
    gap: 0.85rem;
    font-weight: 600;
    font-size: var(--text-lg);
    letter-spacing: -0.01em;
  }
  .lock-layout {
    flex: 1;
    min-height: 0;
    overflow-y: auto;
    overscroll-behavior: contain;
    display: grid;
    grid-template-columns: minmax(0, 1.15fr) minmax(22rem, 0.85fr);
    gap: clamp(2rem, 6vw, 5rem);
    align-items: center;
    /* Edge to edge, so scrolling does not cut the card's shadow at the sides. */
    margin: 0 calc(-1 * var(--edge));
    padding: var(--space-4) max(var(--edge), calc((100% - 76rem) / 2));
  }
  .hero {
    text-align: center;
    /* Centred in what is visible, not in a form taller than the window. */
    align-self: start;
    position: sticky;
    top: max(0px, calc(50% - 9rem));
  }
  .core {
    display: grid;
    place-items: center;
    margin: 0 auto var(--space-6);
  }
  .hero-message {
    min-height: 5.5rem;
  }
  .hero-title {
    font-size: clamp(1.7rem, 4vw, 2.6rem);
    font-weight: 600;
    margin: 0;
  }
  .unreachable { margin-top: var(--space-3); display: grid; gap: var(--space-2); text-align: left; }
  .unreachable pre { white-space: pre-wrap; font-size: var(--text-xs); color: var(--text-2); background: var(--sunken); border-radius: var(--r-md); padding: var(--space-2); margin: var(--space-1) 0 0; }
  .unreachable summary { cursor: pointer; font-size: var(--text-sm); color: var(--text-2); }
  .unreachable-help { margin: 0; font-size: var(--text-xs); color: var(--text-3); }
  .unreachable-actions { display: flex; gap: var(--space-2); }
  .hero-sub {
    color: var(--text-2);
    font-size: clamp(1.05rem, 2vw, 1.3rem);
    margin: 0;
  }
  .panel {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: var(--r-lg);
    padding: clamp(1.25rem, 4vw, 2.4rem);
    box-shadow: var(--shadow-2);
  }
  .panel h1 {
    text-align: center;
    font-size: clamp(1.7rem, 4vw, 2.1rem);
    margin: 0 0 var(--space-3);
  }
  .intro {
    color: var(--text-2);
    text-align: center;
    margin: 0;
  }
  form {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    margin-top: var(--space-4);
  }
  label {
    font-weight: 500;
  }
  .field {
    position: relative;
    display: flex;
    align-items: center;
  }
  .field-icon {
    position: absolute;
    left: 0.9rem;
    display: inline-flex;
    color: var(--text-2);
    pointer-events: none;
  }
  .field input {
    flex: 1;
    min-width: 0;
    min-height: 3rem;
    padding: 0 var(--space-3) 0 2.6rem;
    border-radius: 0.75rem;
  }
  .field input#password {
    padding-right: 3rem;
  }
  .eye-toggle {
    position: absolute;
    right: 0.35rem;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    min-width: 44px;
    min-height: 44px;
    border: none;
    border-radius: 0.6rem;
    background: transparent;
    color: var(--text-2);
    cursor: pointer;
  }
  .eye-toggle:hover {
    color: var(--text-1);
  }
  .submit {
    margin-top: var(--space-3);
    width: 100%;
    min-height: 48px;
    font-weight: 600;
  }
  .divider {
    display: flex;
    align-items: center;
    gap: var(--space-3);
    color: var(--text-2);
    font-size: var(--text-sm);
    margin: var(--space-3) 0;
  }
  .divider::before,
  .divider::after {
    content: "";
    flex: 1;
    height: 1px;
    background: var(--border);
  }
  .secondary {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: var(--space-2);
    width: 100%;
    min-height: 48px;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 0.75rem;
    color: var(--text-1);
    font-weight: 500;
    cursor: pointer;
  }
  .secondary + .secondary,
  form + .secondary { margin-top: var(--space-3); }
  .secondary + .instance-option {
    margin-top: var(--space-3);
  }
  .secondary:hover {
    border-color: var(--accent-border);
  }
  /* REM-LAUNCH-02 — the isolation explanation belongs to the control, so it is
     grouped with it rather than floating as a fourth item in the stack. */
  .instance-option {
    display: grid;
    gap: var(--space-2);
  }
  /* Another instance starts on the computer that runs Raiker, never on a phone or tablet. */
  @media (pointer: coarse) { .instance-option { display: none; } }
  .instance-note {
    margin: 0;
    color: var(--text-3);
    font-size: var(--text-xs);
    line-height: 1.45;
    text-align: center;
  }
  .instance-note.recovery-note { margin-top: var(--space-3); }
  .eye-toggle:focus-visible,
  .secondary:focus-visible,
  .verify:focus-visible,
  .error:focus-visible {
    outline: 2px solid var(--focus-ring);
    outline-offset: 2px;
  }
  .privacy {
    display: flex;
    gap: var(--space-2);
    margin-top: var(--space-4);
    padding: var(--space-3);
    border-radius: 0.9rem;
    background: var(--accent-soft);
    border: 1px solid var(--accent-border);
    font-size: var(--text-md);
  }
  .privacy-icon {
    display: inline-flex;
    color: var(--accent);
    margin-top: 0.1rem;
  }
  .privacy strong {
    color: var(--accent-strong);
  }
  .privacy p {
    margin: 0.15rem 0 0;
    color: var(--text-2);
  }
  .error {
    color: var(--danger);
    margin: var(--space-2) 0 0;
  }
  .recovered {
    color: var(--text-2);
    margin: var(--space-2) 0 0;
  }
  /* BUG-323 — above the unlock heading, so it needs room below as well. */
  .restored-notice { margin-bottom: var(--space-4); overflow-wrap: anywhere; }
  /* Shown only if the check takes longer than 400 ms, so a quick reload does not flash it. */
  @keyframes verify-appear { from { visibility: hidden; } to { visibility: visible; } }
  .verify {
    animation: verify-appear 0s 400ms both;
    display: flex;
    align-items: center;
    justify-content: center;
    gap: var(--space-2);
    margin-bottom: var(--space-3);
    color: var(--text-2);
  }
  .spinner {
    width: 1rem;
    height: 1rem;
    border-radius: 999px;
    border: 2px solid var(--border);
    border-top-color: var(--accent);
    animation: spin 900ms linear infinite;
  }
  @keyframes spin {
    to {
      transform: rotate(1turn);
    }
  }
  .status-bar {
    flex: none;
    background: var(--sunken);
    color: var(--text-1);
    border-radius: 1rem;
    padding: var(--space-3) var(--space-5);
    max-width: 76rem;
    width: 100%;
    margin: var(--space-4) auto 0;
  }
  .status-item {
    display: flex;
    align-items: center;
    gap: var(--space-3);
  }
  .status-dot {
    width: 0.65rem;
    height: 0.65rem;
    border-radius: 999px;
    background: var(--text-3);
  }
  .status-dot.ok {
    background: var(--success);
  }
  .status-dot.bad {
    background: var(--danger);
  }
  .status-text {
    display: flex;
    flex-direction: column;
  }
  .status-label {
    font-size: var(--text-xs);
    color: var(--text-3);
  }
  .status-value {
    font-size: var(--text-md);
  }
  @media (prefers-reduced-motion: reduce) {
    .spinner {
      animation: none;
    }
  }
  /* A phone: one column, the form first in reach, the ring small above it. */
  @media (max-width: 47.9rem) and (min-height: 30.01rem) {
    .lock-layout { grid-template-columns: minmax(0, 1fr); gap: var(--space-4); align-content: start; }
    .hero { position: static; }
    .core { margin-bottom: var(--space-3); }
    .core :global(.logo) { width: 5rem; height: auto; }
    /* Room for the usual two lines, so the form does not move down under a
       finger when the server answers. */
    .hero-message { min-height: 3.75rem; }
  }
  /* A phone on its side: greeting and form side by side, or the greeting alone
     fills the window and the form starts out of sight. */
  @media (max-height: 30rem) {
    .lock-layout { grid-template-columns: minmax(0, 0.7fr) minmax(0, 1fr); gap: var(--space-4); align-items: start; padding-block: var(--space-2); }
    .core { margin-bottom: var(--space-2); }
    .core :global(.logo) { width: 4rem; height: auto; }
    .hero { top: 0; }
    .hero-title { font-size: var(--text-xl); }
    .hero-sub { font-size: var(--text-md); }
  }
  /* Little room: the status is one slim line, so the form keeps the height. */
  @media (max-width: 47.9rem), (max-height: 40rem) {
    .lock-screen { --edge: var(--space-4); padding-block: var(--space-3); }
    .status-bar { margin-top: var(--space-2); padding: var(--space-2) var(--space-4); }
    .status-label { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }
    .status-value { font-size: var(--text-sm); }
  }
</style>
