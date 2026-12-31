<script lang="ts">
  // BUG-40 — the menu-bar control, in the app.
  //
  // `docs/architecture/DESKTOP_DISTRIBUTION_DESIGN.md` asks for a tray/menu-bar control that
  // shows running / paused / needs attention / stopped and offers Open, Pause,
  // Restart and Quit, with quitting reporting waiting work before it stops.
  // This is that control, mounted in the top bar rather than in the OS tray: a
  // native tray needs a packaged binary per platform, and the *behaviour* — an
  // honest state, in-flight work named, and a quit that tells you what it would
  // interrupt — is what the owner actually needs and does not have to wait for
  // a signed installer to get. "Open Raiker" is the one tray action with no
  // meaning here: you are already looking at it.
  //
  // BUG-44 adds the other half of "understand whether it is running": what
  // *this* Raiker is. A signed release from a channel, an unsigned test build,
  // or a source checkout — read from the record the build wrote inside the
  // artifact, so the panel cannot claim provenance the installation does not
  // have. Applying an update is deliberately not offered here: replacing the
  // tree this process runs from, from this process, is the wrong place for it.
  import { leaveSurface } from "../dialogMotion";
  import { onMount } from "svelte";
  import Icon from "./Icon.svelte";
  import { explain } from "../explain";
  import { api, ApiError } from "../api";
  import type { HostStatusView, UpdateStatusView } from "../apiTypes";
  import { OPEN_HOST, hostSummary } from "../hostSummary.svelte";
  import { isPhone, onAnotherDevice } from "../phone.svelte";

  let { returnFocusTo = undefined, onBack = undefined }: {
    /** On a phone the panel opens from More, so closing goes back there. */
    returnFocusTo?: HTMLElement;
    onBack?: () => void;
  } = $props();
  const phone = $derived(isPhone());
  /** Quit, Restart and starting on its own are refused from another device. */
  const elsewhere = onAnotherDevice();
  const here = elsewhere ? "The computer Raiker runs on" : "This computer";
  const onlyHere = elsewhere ? "Only the computer Raiker runs on" : "This computer only";

  let host = $state<HostStatusView | null>(null);

  // BUG-358 — the running host's own account of how it is reached.
  function accessLine(access: HostStatusView["access"] | undefined): string {
    if (!access || access.mode === "local" || access.address === null) {
      return access?.state === "pending_restart"
        ? `${onlyHere}, until Raiker restarts with remote access.`
        : access?.state === "suspended"
          ? `${onlyHere} — remote access is suspended.`
          : `${onlyHere}.`;
    }
    const how = access.mode === "proxy" ? "your reverse proxy" : "your private network";
    if (access.state === "suspended") return `Remote access through ${how} is suspended.`;
    if (access.state === "disabled") return `${onlyHere} — remote access is turned off.`;
    return `${here}, and other devices through ${how}.`;
  }
  let build = $state<UpdateStatusView | null>(null);
  // Until a read has come back there is nothing to report. Saying "not
  // answering" or "nothing is in flight" before then states a fact nobody has.
  let hostRead = $state(false);
  let buildRead = $state(false);
  let checking = $state(false);
  let open = $state(false);
  let busy = $state(false);
  let notice = $state<string | null>(null);
  // Set when an action reported work in flight. The second press is a different
  // decision from the first, made with the interruption in front of you.
  let confirming = $state<"quit" | "restart" | null>(null);
  let trigger = $state<HTMLButtonElement>();

  const TONES: Record<string, string> = {
    running: "ok",
    paused: "warn",
    "needs attention": "warn",
    stopped: "danger",
  };
  const tone = $derived(TONES[host?.state ?? ""] ?? "neutral");
  /** Said in words on the bar only when the host is not simply running. */
  const trouble = $derived(host !== null ? (tone === "ok" ? "" : host.state) : hostRead ? "Not answering" : "");

  $effect(() => {
    hostSummary.label = host?.state ?? (hostRead ? "not answering" : "");
    hostSummary.tone = tone;
    hostSummary.trouble = trouble;
  });
  let backButton = $state<HTMLButtonElement>();
  $effect(() => {
    if (open && phone) backButton?.focus();
  });
  onMount(() => {
    const show = () => { if (!open) toggle(); };
    window.addEventListener(OPEN_HOST, show);
    return () => window.removeEventListener(OPEN_HOST, show);
  });

  // The dot on the bar has to be true before anyone opens the panel, so the
  // state is read at the start and once a minute while this page is in view.
  // One that is not answering is asked every few seconds: it is usually only
  // restarting, and the bar should not go on saying so once it is back.
  const STATE_POLL_MS = 60_000;
  const RETRY_POLL_MS = 5_000;
  onMount(() => {
    void readHost();
    let readAt = Date.now();
    const timer = window.setInterval(() => {
      if (document.visibilityState !== "visible" || open) return;
      if (host !== null && Date.now() - readAt < STATE_POLL_MS) return;
      readAt = Date.now();
      void readHost();
    }, RETRY_POLL_MS);
    return () => window.clearInterval(timer);
  });

  async function readHost() {
    try {
      host = await api.host();
    } catch {
      // A host that cannot answer is a host that is not running as far as this
      // control is concerned — but the page is still up, so say the honest
      // thing rather than blanking the control.
      host = null;
    } finally {
      hostRead = true;
    }
  }

  async function load() {
    await readHost();
    try {
      // A local read: provenance, the pinned channel, and retained recovery
      // points. It makes no outbound request, which is why it can run on open.
      build = await api.hostUpdate();
    } catch {
      build = null;
    } finally {
      buildRead = true;
    }
  }

  // What the build line says, and how loudly. A release needs no platform
  // certificate, so "unsigned" is a fact and not a warning.
  const BUILD_TONES: Record<string, string> = {
    source_checkout: "neutral",
    no_channel: "neutral",
    unsigned_build: "neutral",
    // REM-SET-UPDATES — an installation nobody has checked is unknown, not
    // current. It reached this map as `up_to_date` and was drawn in the same
    // tone as a host that had asked and been told there was nothing newer.
    not_checked: "neutral",
    up_to_date: "ok",
    available: "warn",
    unreachable: "warn",
  };
  const buildTone = $derived(BUILD_TONES[build?.state ?? ""] ?? "neutral");
  const buildLabel = $derived(
    build === null
      ? "unknown"
      : build.installation.packaged
        ? build.installation.signed
          ? "signed release"
          : "unsigned build"
        : "source checkout",
  );

  async function checkForUpdates() {
    checking = true;
    notice = null;
    try {
      build = await api.checkHostUpdate();
      notice = build.message;
    } catch {
      notice = "The update check could not be carried out.";
    } finally {
      checking = false;
    }
  }

  function toggle() {
    if (open) {
      close();
      return;
    }
    open = true;
    notice = null;
    confirming = null;
    void load();
  }

  function close() {
    open = false;
    (trigger ?? returnFocusTo)?.focus();
  }

  // RU-13 — register the per-user host from here, not only from a terminal.
  async function keepRunning(action: "install" | "uninstall") {
    busy = true;
    notice = null;
    try {
      host = await api.setHostService(action);
      notice =
        action === "install" && host.service.registered && !host.service.owns_host
          ? `Handing Raiker over to ${host.service.mechanism}. This tab will reconnect once the host is back.`
          : action === "install"
            ? "Raiker now starts when you sign in and starts again after Restart or a crash."
            : "Raiker no longer starts on its own. It keeps running until you quit it.";
    } catch (error) {
      notice = error instanceof ApiError ? error.message : "That did not work. Nothing was changed.";
    } finally {
      busy = false;
    }
  }

  async function act(action: "pause" | "resume" | "quit" | "restart", confirm = false) {
    busy = true;
    notice = null;
    try {
      const result =
        action === "pause"
          ? await api.pauseHost()
          : action === "resume"
            ? await api.resumeHost()
            : action === "quit"
              ? await api.quitHost(confirm)
              : await api.restartHost(confirm);
      host = result;
      if (!result.ok && result.reason_code === "waiting_work") {
        confirming = action === "quit" ? "quit" : "restart";
        return;
      }
      confirming = null;
      notice =
        action === "pause"
          ? "Paused. Scheduled work will not start until you resume."
          : action === "resume"
            ? "Resumed. Scheduled work starts again from the next tick."
            : action === "quit"
              ? "Stopping at the next safe boundary. This tab will lose its connection."
              : "Restarting. This tab will reconnect once the host is back.";
    } catch (error) {
      notice =
        error instanceof ApiError && error.reasonCode === "not_registered"
          ? "Raiker is not registered to start in the background, so nothing would start it again. Register it first, or quit and start it yourself."
          : error instanceof ApiError && error.reasonCode === "restart_not_supported"
            ? "This registration starts Raiker at sign-in. To restart, quit Raiker and open it again."
          : "That action could not be carried out. Raiker is still running as it was; try again.";
    } finally {
      busy = false;
    }
  }

  $effect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") close();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });
</script>

<div class="host-wrap">
  {#if !phone}
  <button
    type="button"
    class="btn btn-ghost icon-only host-btn"
    class:worded={trouble !== ""}
    title={host ? `Host: ${host.state}` : "Host status"}
    aria-label={host ? `Host: ${host.state}` : "Host status"}
    aria-expanded={open}
    onclick={toggle}
    bind:this={trigger}
  >
    <!-- Words only when the host is not simply running. -->
    <span class="host-mark" aria-hidden="true"><Icon name="host" size="md" /><span class={`dot tone-${tone}`}></span></span>
    {#if trouble}<span class="host-state">{trouble}</span>{/if}
  </button>
  {/if}

  {#if open}
    <button type="button" class="panel-backdrop" out:leaveSurface aria-label="Close host control" tabindex="-1" onclick={close}></button>
    <section class="panel popover-enter" out:leaveSurface aria-label="Host control">
      <div class="panel-head">
        {#if phone}
          <button type="button" class="btn btn-ghost icon-only" aria-label="Back to More" title="Back to More"
            bind:this={backButton} onclick={() => { close(); onBack?.(); }}><Icon name="chevron-left" size="md" /></button>
        {/if}
        <strong class="panel-title">Raiker host</strong>
        <span class={`badge state tone-${tone}`}>{host?.state ?? (hostRead ? "not answering" : "reading…")}</span>
      </div>
      <p class="detail" role="status">{host?.detail ?? (hostRead ? "The host is not answering. It may be starting or already stopped." : "Reading the host…")}</p>

      {#if host}
        <dl class="property-list">
          <!-- Where this workspace runs. It was a line of permanent
               prose at the foot of the navigation rail, which is chrome saying
               the same thing on every page whether or not it is what the owner
               came to check. It belongs with the rest of the host's posture. -->
          <!-- BUG-358 — what the running host reports, not a promise: how other
               devices reach it is set in Settings → Security → Remote access. -->
          {#if elsewhere}<dt>You are on</dt><dd>Another device</dd>{/if}
          <dt>Reachable from</dt>
          <dd data-testid="host-access">{accessLine(host.access)} <a href="#/settings?tab=security">Remote access</a></dd>
          {#if host.pid !== null}<dt>Process</dt><dd class="mono">{host.pid}{host.port !== null ? ` · port ${host.port}` : ""}</dd>{/if}
          <dt>Starts on its own</dt>
          <dd data-testid="host-service">
            {host.service.registered
              ? `Yes — ${host.service.mechanism}${host.service.runs_signed_out ? ", and keeps running while you are signed out" : ""}`
              : host.service.supported
                ? "No — Raiker stops when you quit it or sign out."
                : host.service.note}
            {#if host.service.supported && !elsewhere}
              <button
                type="button"
                class="btn btn-soft btn-sm keep-running"
                disabled={busy}
                onclick={() => keepRunning(host?.service.registered ? "uninstall" : "install")}
              >
                {host.service.registered ? "Stop keeping Raiker running" : "Keep Raiker running"}
              </button>
            {/if}
          </dd>
          {#if host.service.registered && !host.restartable && !elsewhere}
            <dt>Restart</dt>
            <dd>Starts at sign-in; to restart, quit Raiker and open it again.</dd>
          {/if}
        </dl>
      {/if}

      <div class="work" aria-label="Background work">
        <h4>Background work</h4>
        {#if !host}
          <p class="quiet">{hostRead ? "What is running could not be read." : "Reading what is running…"}</p>
        {:else if host.waiting.length === 0}
          <p class="quiet">{elsewhere ? "Nothing is running." : "Nothing is in flight. Quitting interrupts no work."}</p>
        {:else}
          <ul>
            {#each host.waiting as item (item.kind)}
              <li><strong>{item.label}</strong><span>{item.detail}</span></li>
            {/each}
          </ul>
        {/if}
      </div>

      <!-- BUG-44 — what this installation is. Never a claim the record does
           not support: no record means "source checkout", stated plainly. -->
      <div class="build" aria-label="Install and updates">
        <h4>Install &amp; updates</h4>
        {#if build === null}
          <p class="quiet">{buildRead ? "This build could not be identified." : "Reading this build…"}</p>
        {:else}
          <dl class="property-list">
            <dt>This build</dt>
            <dd>
              <span class={`badge state tone-${buildTone}`}>{buildLabel}</span>
              <span class="mono build-version">
                {build.installation.version}{build.installation.target ? ` · ${build.installation.target}` : ""}
              </span>
            </dd>
            <dt>Update channel</dt>
            <dd>
              {build.channel
                ? `${build.channel.channel} · ${build.channel.url}`
                : "None. You install new versions yourself."}
            </dd>
            {#if build.recovery_points.length > 0}
              <dt>Roll back to</dt>
              <dd>{build.recovery_points.map((point) => point.version).join(", ")}</dd>
            {/if}
          </dl>
          {#if build.state === "source_checkout"}
            <p class="quiet build-message" use:explain>{build.message}</p>
          {:else}
            <p class="quiet build-message">{build.message}</p>
          {/if}
          {#if build.available || build.download}
            <!-- Settings now applies a verified update through the external
                 helper, so this panel points at that rather than at a command
                 line the owner would otherwise have to leave the app to run. -->
            <p class="confirm" role="status">
              Version {(build.available ?? build.download)?.version} is available.
              <a href="#/settings?tab=updates">Update in Settings</a>.
            </p>
          {/if}
          <button
            type="button"
            class="btn btn-ghost btn-sm check-updates"
            disabled={checking}
            onclick={() => checkForUpdates()}
          >
            <Icon name="refresh" size="sm" /> {checking ? "Checking…" : "Check for updates"}
          </button>
        {/if}
      </div>

      {#if confirming}
        <p class="confirm" role="alert">
          {confirming === "quit" ? "Quitting" : "Restarting"} now would interrupt the work above.
          Press {confirming === "quit" ? "Quit" : "Restart"} again to go ahead.
        </p>
      {/if}
      {#if notice}<p class="notice" role="status">{notice}</p>{/if}

      <div class="actions">
        {#if host?.paused}
          <button type="button" class="btn btn-soft btn-sm" disabled={busy} onclick={() => act("resume")}>
            <Icon name="play" size="sm" /> Resume
          </button>
        {:else}
          <button type="button" class="btn btn-sm" disabled={busy || !host} onclick={() => act("pause")}>
            <Icon name="hand" size="sm" /> Pause
          </button>
        {/if}
        {#if !elsewhere}
        <button
          type="button"
          class="btn btn-sm"
          disabled={busy || !host?.restartable}
          title={host?.restartable ? undefined : host?.service.registered ? "Quit Raiker and open it again to restart." : "Raiker is not registered to start in the background, so nothing would start it again."}
          onclick={() => act("restart", confirming === "restart")}
        >
          <Icon name="refresh" size="sm" /> Restart
        </button>
        <button type="button" class="btn btn-danger btn-sm" disabled={busy || !host} onclick={() => act("quit", confirming === "quit")}>
          <Icon name="stop" size="sm" /> Quit
        </button>
        {/if}
      </div>
      {#if elsewhere}<p class="quiet">Quit and restart Raiker on the computer it runs on.</p>{/if}
      <p class="foot">Pause stops new scheduled work. A run you have already approved still finishes.</p>
    </section>
  {/if}
</div>

<style>
  .keep-running {
    display: block;
    margin-top: var(--space-2, 0.5rem);
  }
  .host-wrap { position: relative; }
  .host-btn { position: relative; font-size: var(--text-xs); }
  .host-wrap .host-btn.icon-only.worded { width: auto; padding: 0 0.6rem; gap: 0.45rem; }
  .host-mark { position: relative; display: inline-flex; }
  .host-mark .dot { position: absolute; right: -0.2rem; bottom: -0.15rem; box-shadow: 0 0 0 2px var(--surface); }
  .host-state { display: inline-block; }
  .host-state::first-letter { text-transform: uppercase; }
  .dot { width: 0.5rem; height: 0.5rem; border-radius: var(--r-pill); background: var(--text-3); }
  .dot.tone-ok { background: var(--ok); }
  .dot.tone-warn { background: var(--warn); }
  .dot.tone-danger { background: var(--danger); }
  .panel-backdrop { position: fixed; inset: 0; z-index: var(--z-popover); border: 0; background: transparent; cursor: default; }
  .panel {
    position: absolute; right: 0; top: calc(50% + var(--topbar-h) / 2 + 4px); z-index: var(--z-popover-panel); --menu-origin: top right;
    width: min(23rem, 88vw);
    border: 1px solid var(--border); border-radius: var(--r-md);
    background: var(--raised); box-shadow: var(--shadow-2);
    padding: var(--space-3); display: grid; gap: var(--space-3);
  }
  .panel-head { display: flex; align-items: center; justify-content: space-between; gap: var(--space-2); }
  .detail, .quiet, .foot { margin: 0; color: var(--text-2); font-size: var(--text-sm); }
  .foot { color: var(--text-3); font-size: var(--text-xs); }
  .work h4, .build h4 { margin: 0 0 0.35rem; font-size: var(--text-xs); color: var(--text-3); }
  .build { display: grid; gap: 0.4rem; border-top: 1px solid var(--border); padding-top: var(--space-3); }
  .build dd { display: flex; flex-wrap: wrap; align-items: center; gap: 0.35rem; }
  .build-version { font-size: var(--text-xs); color: var(--text-2); }
  .build-message { font-size: var(--text-xs); }
  .build a { color: inherit; }
  .check-updates { justify-self: start; }
  .work ul { list-style: none; margin: 0; padding: 0; display: grid; gap: 0.4rem; }
  .work li { display: grid; gap: 0.1rem; font-size: var(--text-sm); }
  .work li span { color: var(--text-2); font-size: var(--text-xs); }
  .confirm {
    margin: 0; font-size: var(--text-sm); padding: 0.45rem 0.6rem; border-radius: var(--r-sm);
    background: var(--warn-soft); border: 1px solid var(--warn-border); color: var(--text-1);
  }
  .notice { margin: 0; font-size: var(--text-sm); color: var(--text-2); }
  .actions { display: flex; flex-wrap: wrap; gap: 0.4rem; }
  .state { display: inline-block; }
  .state::first-letter { text-transform: uppercase; }
  /* Never taller than the window under the bar: a phone on its side is short. */
  .panel { max-height: calc(100dvh - var(--topbar-h) - 1rem); overflow-y: auto; overscroll-behavior: contain; }
  /* A phone: a page under the bar, so STOP above it still takes one tap. */
  @media (max-width: 40rem) {
    .panel-backdrop { top: var(--topbar-h); }
    .panel {
      position: fixed; inset: var(--topbar-h) 0 0; width: auto; max-height: none; align-content: start;
      border: 0; border-radius: 0; box-shadow: none; background: var(--bg);
      padding: var(--space-2) var(--space-4) calc(var(--space-5) + env(safe-area-inset-bottom));
    }
    .panel-head { justify-content: flex-start; margin-left: -.6rem; }
    .panel-title { flex: 1; font-size: var(--text-md); }
    .actions .btn, .keep-running { min-height: 2.75rem; }
    .actions .btn { flex: 1 1 8rem; }
  }
</style>
