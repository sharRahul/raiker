<script lang="ts">
  import { leaveSurface } from "../dialogMotion";
  import { onMount } from "svelte";
  import type { Notification as RaikerNotification } from "../apiTypes";
  import { NOTICES_CHANGED, NOTICE_RECORD, announceNoticesChanged, noticeJourney, noticeActionLabel } from "../noticeDestination";
  import { failure } from "../errorCopy";
  import { api } from "../api";
  import { publishPendingApprovalCount, subscribeApprovalResolved } from "../approvalResume";
  import { relativeTime } from "../format";
  import Icon from "./Icon.svelte";
  import { hostSummary } from "../hostSummary.svelte";
  import { isPhone } from "../phone.svelte";
  import HostControl from "./HostControl.svelte";
  import StopSwitch from "./StopSwitch.svelte";
  import LiveWorkLine from "./LiveWorkLine.svelte";
  import { WORK_MODES } from "../nav";
  import { shortcutLabel, shortcutSpoken } from "../shortcutLabel";
  import { desktopBridge } from "../desktopShell";
  import { BACKUPS_CHANGED, TOP_BAR_BACKUP_STALE_DAYS, backupReminder } from "../backupReminder";
  import type { BackupView } from "../generated/apiContract";

  // The top bar carries the shell's own controls only. The project selector
  // moved into Build, where the execution boundary it sets is visible for the
  // whole session; the theme toggle moved into Settings, where a preference
  // belongs. A global selector that silently retargeted every surface was the
  // thing worth removing: nothing about a page told you which project it meant.
  let { title, hint, current = "", quietHeader = false, connecting = false,
    navigationOpen = true, compactNavigation = false, onNavigationToggle = () => {},
    onOpenAllPages = () => {}, onOpenPalette = () => {}, onOpenHelp = () => {} }: {
    title: string;
    hint: string;
    /** The active route id, so the Work-mode switch can mark itself. */
    current?: string;
    /** Compact work surfaces use the mode switch in place of the visible route heading. */
    quietHeader?: boolean;
    connecting?: boolean;
    navigationOpen?: boolean;
    compactNavigation?: boolean;
    onNavigationToggle?: (trigger: HTMLElement) => void;
    /** Opens the window holding Settings and every page not on the rail. */
    onOpenAllPages?: (trigger: HTMLElement) => void;
    /** Opens the command palette. */
    onOpenPalette?: () => void;
    /** Opens the help panel on this page's article. */
    onOpenHelp?: () => void;
  } = $props();

  // Approvals came off the rail. A decision waiting on you is not a
  // place you navigate to, it is a thing that arrives, so it is a counted
  // button here: visible from every route rather than only when the sidebar is.
  /** How often the count is re-read while the window is visible. */
  const APPROVALS_POLL_MS = 15000;
  let pendingApprovals = $state(0);
  async function loadApprovals() {
    try {
      // An approval past its time limit can no longer be decided, so
      // it is not "waiting on you": it is a turn marked not done.
      const count = (await api.approvals("pending")).filter((item) => !item.is_expired).length;
      if (count !== pendingApprovals) publishPendingApprovalCount(count);
      pendingApprovals = count;
      // The desktop tray shows a dot while a decision waits.
      desktopBridge()?.setAttention?.(pendingApprovals);
    } catch {
      // A failed read leaves the last known count. Never a broken shell.
    }
  }

  // Beta plan, area 6 — a backup reminder from every page once no verified
  // backup is newer than two weeks. Read on mount, re-read on a slow cadence
  // (a backup ages by the day, not the second) and whenever a backup is made,
  // verified or removed on this page. A failed read shows nothing: the shell
  // never nags on a guess.
  const BACKUPS_POLL_MS = 10 * 60 * 1000;
  let backups = $state<BackupView[] | null>(null);
  let backupsReadAt = $state(new Date());
  const backupNote = $derived(backupReminder(backups, backupsReadAt, TOP_BAR_BACKUP_STALE_DAYS));
  async function loadBackups() {
    try {
      const listed = await api.backups();
      backups = Array.isArray(listed?.backups) ? listed.backups : null;
    } catch {
      backups = null;
    }
    backupsReadAt = new Date();
  }

  // Owner-scoped notifications, reachable from every route. Reads are
  // independent of shell health: a failed read retains the last list and
  // offers Retry, rather than claiming that the inbox is empty.
  let notifications = $state<RaikerNotification[]>([]);
  let notificationsLoading = $state(true);
  let notificationsError = $state<string | null>(null);
  let notificationsLoaded = $state(false);
  let notificationRead = 0;
  let panelOpen = $state(false);
  let marking = $state(false);
  let notificationTrigger = $state<HTMLButtonElement>();
  let moreButton = $state<HTMLButtonElement>();
  const phone = $derived(isPhone());
  const moreLabel = $derived(
    phone && hostSummary.trouble ? `More pages and settings (host: ${hostSummary.trouble.toLowerCase()})` : "More pages and settings",
  );
  const unread = $derived(notifications.filter((n) => !n.read));
  const navigationLabel = $derived(
    compactNavigation ? (navigationOpen ? "Close navigation" : "Open navigation") : (navigationOpen ? "Collapse navigation" : "Expand navigation"),
  );
  // Icon-only controls carry their name as a tooltip too, in the
  // same words, so a pointer user learns what each one is without guessing.
  const approvalsLabel = $derived(
    pendingApprovals > 0 ? `Approvals (${pendingApprovals} waiting on you)` : "Approvals",
  );
  /** Unread notices plus the standing backup reminder, which lives in this panel. */
  // Item 13 — Approvals is part of the bell: one count, and the panel's top
  // row opens the decisions waiting on you.
  const attentionCount = $derived(unread.length + (backupNote !== null ? 1 : 0) + pendingApprovals);
  const notificationsLabel = $derived(
    pendingApprovals > 0
      ? `Notifications (${approvalsLabel.replace(/^Approvals \((.*)\)$/, "$1")}${unread.length > 0 ? `, ${unread.length} unread` : ""})`
      : attentionCount > 0 ? `Notifications (${attentionCount} unread)` : "Notifications",
  );

  async function loadNotifications() {
    const read = ++notificationRead;
    notificationsLoading = true;
    try {
      const listed = await api.notifications();
      if (read !== notificationRead) return;
      notifications = listed;
      notificationsLoaded = true;
      notificationsError = null;
    } catch (error) {
      if (read !== notificationRead) return;
      notificationsError = failure("Notifications could not be read", notificationsLoaded && notifications.length > 0 ? "The list below is the last successful read." : "Whether anything needs you is unknown.", "Try again.", error);
    } finally {
      if (read === notificationRead) notificationsLoading = false;
    }
  }

  function togglePanel() {
    if (panelOpen) {
      closePanel();
    } else {
      panelOpen = true;
      void loadNotifications();
    }
  }

  function closePanel() {
    panelOpen = false;
    notificationTrigger?.focus();
  }

  let markAllError = $state("");
  async function markAllRead() {
    marking = true;
    markAllError = "";
    try {
      for (const n of unread) {
        await api.markNotificationRead(n.notification_id);
        notifications = notifications.map(item => item.notification_id === n.notification_id ? { ...item, read: true } : item);
      }
    } catch {
      markAllError = "Some notifications couldn’t be marked as read. Try Mark all read again.";
    } finally {
      marking = false;
      announceNoticesChanged();
    }
  }

  onMount(() => {
    void loadNotifications();
    void loadApprovals();
    void loadBackups();
    // The count was read once, on mount, so a decision made in Chat,
    // on Approvals or in another tab left it showing until a reload. It is
    // re-read when a decision is announced and on the same cadence as the
    // floating card's own read.
    const stopResolved = subscribeApprovalResolved(() => void loadApprovals());
    const approvalsTimer = setInterval(() => {
      if (document.visibilityState === "visible") void loadApprovals();
    }, APPROVALS_POLL_MS);
    const backupsTimer = setInterval(() => {
      if (document.visibilityState === "visible") void loadBackups();
    }, BACKUPS_POLL_MS);
    const rereadBackups = () => void loadBackups();
    window.addEventListener(BACKUPS_CHANGED, rereadBackups);
    // The dock marks a notice read when the page shows its subject.
    // The count re-reads then, instead of disagreeing until the next poll.
    const reread = () => void loadNotifications();
    window.addEventListener(NOTICES_CHANGED, reread);
    return () => {
      notificationRead += 1;
      window.removeEventListener(NOTICES_CHANGED, reread);
      window.removeEventListener(BACKUPS_CHANGED, rereadBackups);
      stopResolved();
      clearInterval(approvalsTimer);
      clearInterval(backupsTimer);
    };
  });

  $effect(() => {
    if (!panelOpen) return;
    const closeForEscape = (event: KeyboardEvent) => {
      if (event.key === "Escape") closePanel();
    };
    window.addEventListener("keydown", closeForEscape);
    return () => window.removeEventListener("keydown", closeForEscape);
  });
</script>

{#snippet bell()}
    <div class="bell-wrap">
      <button
        type="button"
        class="btn btn-ghost icon-only bell"
        aria-label={notificationsLabel}
        title={notificationsLabel}
        aria-expanded={panelOpen}
        onclick={togglePanel}
        bind:this={notificationTrigger}
      >
        <Icon name="bell" size="md" />
        {#if attentionCount > 0}<span class="badge badge-count tone-solid unread-count">{attentionCount}</span>{/if}
      </button>
      {#if panelOpen}
        <button
          type="button"
          class="panel-backdrop"
          out:leaveSurface
          aria-label="Close notifications"
          tabindex="-1"
          onclick={closePanel}
        ></button>
        <section class="panel popover-enter" out:leaveSurface aria-label="Notification panel">
          <div class="panel-head">
            <strong>Notifications</strong>
            {#if unread.length > 0}
              <button type="button" class="btn btn-ghost btn-sm" onclick={markAllRead} disabled={marking}>
                {marking ? "Marking…" : "Mark all read"}
              </button>
            {/if}
          </div>
          {#if pendingApprovals > 0}
            <a class="backup-reminder" href="#/approvals" onclick={closePanel}>
              <Icon name="approvals" size="md" />
              <span><strong>{pendingApprovals} decision{pendingApprovals === 1 ? "" : "s"} waiting on you</strong>Open Approvals</span>
            </a>
          {/if}
          {#if backupNote !== null}
            <!-- No verified backup in two weeks. A standing reminder, not a
                 stored notice: it stays until a backup is made or verified. -->
            <a class="backup-reminder" href={backupNote.href} onclick={closePanel}>
              <Icon name="warning" size="md" />
              <span><strong>{backupNote.label}</strong>{backupNote.text}</span>
            </a>
          {/if}
          {#if markAllError}<p class="panel-error" role="alert">{markAllError}</p>{/if}
          {#if notificationsError}
            <p class="panel-error" role="alert">{notificationsError}</p>
            <button type="button" class="btn btn-ghost btn-sm" disabled={notificationsLoading} onclick={() => void loadNotifications()}>Retry notifications</button>
          {/if}
          {#if notificationsLoading && !notificationsLoaded}
            <p class="panel-empty" role="status">Loading notifications…</p>
          {:else if notificationsLoaded && notifications.length === 0 && !notificationsError && backupNote === null && pendingApprovals === 0}
            <p class="panel-empty">Nothing to review.</p>
          {:else if notifications.length > 0}
            <ul>
              {#each notifications.slice(0, 8) as n (n.notification_id)}
                <li class:unread={!n.read}>
                  <a class="notice-subject" href={noticeJourney(n)} aria-label={`${noticeActionLabel(n)}: ${n.title}`} onclick={closePanel}><strong>{n.title}</strong></a>
                  <span>{n.body}</span>
                  <time title={n.created_at}>{relativeTime(n.created_at)}</time>
                </li>
              {/each}
            </ul>
          {/if}
          <a class="panel-history" href={NOTICE_RECORD} onclick={closePanel}>View all notifications</a>
        </section>
      {/if}
    </div>
{/snippet}

{#snippet more()}
    <!-- Owner decision, 2026-11-06: use the settings cog for this dropdown.
         Its destinations and keyboard behavior remain owned by the launcher.
         On a phone it is the way to everything the bar has no room for, the
         host included, so it is drawn as More and says when the host is in trouble. -->
    <button
      type="button"
      class="btn btn-ghost icon-only more-button"
      aria-label={moreLabel}
      title={moreLabel}
      aria-haspopup="dialog"
      bind:this={moreButton}
      onclick={(event) => onOpenAllPages(event.currentTarget)}
    >
      <Icon name={phone ? "more" : "settings"} size={phone ? "lg" : "md"} />
      {#if phone && hostSummary.trouble}<span class="more-mark" aria-hidden="true"></span>{/if}
    </button>
{/snippet}

<header class="topbar" class:compact={compactNavigation}>
  <!-- On desktop this collapses to a rail rather than hiding: the icons stay,
       so "Hide"/"Show" described a behaviour the control no longer has. -->
  <div class="navigation-reveal-zone" data-navigation-open={navigationOpen}>
    <button
      type="button"
      class="btn btn-ghost icon-only navigation-toggle"
      aria-label={navigationLabel}
      title={navigationLabel}
      aria-controls="all-navigation"
      aria-expanded={navigationOpen}
      onclick={(event) => onNavigationToggle(event.currentTarget)}
    ><Icon name="panel" size="md" /></button>
  </div>
  <!-- Desktop uses the persistent sidebar; compact windows keep a mode switch
       while navigation is behind the drawer. -->
  <div class="page-id" class:quiet={quietHeader && compactNavigation && !phone}>
    <h1 class="page-title" title={hint}>{title}</h1>
  </div>
  {#if compactNavigation}
    <nav class="modes" aria-label="Work mode">
      {#each WORK_MODES as workMode (workMode.id)}
        <a href={workMode.hash} class="mode" class:active={current === workMode.id}
          aria-label={workMode.label} aria-current={current === workMode.id ? "page" : undefined}>
          <Icon name={workMode.icon} size="sm" /><span class="mode-label">{workMode.label}</span>
        </a>
      {/each}
    </nav>
  {/if}
  <div class="status" role="status" aria-live="polite">
    {#if connecting}<span class="badge">Connecting…</span>{/if}
    <!-- What is running, from every page; absent when nothing is. -->
    <LiveWorkLine />
  </div>
  <div class="controls">
    <!-- The host and STOP stay mounted in one place whatever the width: turning
         a phone on its side must not close a STOP already asked for. The bell
         and More move round them instead. -->
    {#if !phone}
    <button
      type="button"
      class="btn btn-ghost icon-only palette-button"
      aria-label={`Search and commands (${shortcutSpoken("mod", "K")})`}
      title={`Search and commands (${shortcutLabel("mod", "K")})`}
      onclick={onOpenPalette}
    ><Icon name="search" size="md" /></button>
    <button
      type="button"
      class="btn btn-ghost icon-only help-button"
      aria-label="Help"
      title="Help"
      onclick={onOpenHelp}
    ><Icon name="help" size="md" /></button>
      {@render bell()}
      {@render more()}
      <span class="cluster-rule" aria-hidden="true"></span>
    {/if}
    <div class="runtime-cluster">
      <HostControl returnFocusTo={moreButton} onBack={() => { if (moreButton) onOpenAllPages(moreButton); }} />
      <StopSwitch />
    </div>
    {#if phone}
      {@render bell()}
      {@render more()}
    {/if}
  </div>
</header>

<style>
  .topbar{height:var(--topbar-h);display:flex;align-items:center;gap:var(--space-3);padding:0 var(--space-5);flex-shrink:0;position:relative;isolation:isolate;z-index:var(--z-popover)}
  /* Glass on a layer behind the bar, as the composer does: on the bar itself it
     would trap the fixed pop-ups inside it. The edge appears only once
     something is passing underneath. */
  .topbar::before{content:"";position:absolute;inset:0;z-index:-1;background:var(--glass-surface);-webkit-backdrop-filter:var(--glass-blur);backdrop-filter:var(--glass-blur);border-bottom:1px solid transparent;transition:border-color var(--motion-fast) var(--ease),box-shadow var(--motion-fast) var(--ease);pointer-events:none}
  :global(.scrolled) > .topbar::before{border-bottom-color:var(--border);box-shadow:var(--shadow-1)}
  @supports not ((backdrop-filter:blur(1px)) or (-webkit-backdrop-filter:blur(1px))){.topbar::before{background:var(--surface)}}
  .navigation-reveal-zone{width:48px;height:48px;margin-left:-.75rem;display:grid;place-items:center}.navigation-toggle{transition:opacity var(--motion-shell) var(--ease-shell),background var(--motion-fast) var(--ease)}.navigation-reveal-zone[data-navigation-open="false"] .navigation-toggle{opacity:.28}.navigation-reveal-zone:hover .navigation-toggle,.navigation-toggle:focus-visible{opacity:1!important}.page-id{min-width:0}
  /* Visually hidden, not removed: the page keeps exactly one h1 and the
     document outline is unchanged. */
  .page-id.quiet{position:absolute;width:1px;height:1px;padding:0;margin:-1px;overflow:hidden;clip-path:inset(50%);white-space:nowrap;border:0}
  /* What is running shortens before the page's own name does. */
  .page-title{font-size:var(--text-base);margin:0;line-height:1.2;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.status{display:flex;align-items:center;gap:.45rem;margin-left:auto;min-width:0;flex-shrink:1000}.controls{flex-shrink:0}.controls{display:flex;align-items:center;gap:.25rem}
  /* Navigation and attention on one side of the rule, where the
     workspace runs and how it is stopped on the other. */
  .cluster-rule{width:1px;height:1.35rem;background:var(--border);margin:0 .35rem;flex-shrink:0}
  .runtime-cluster{display:flex;align-items:center;gap:.25rem}
  /* A segmented control, not two links: the pair reads as one choice
     with a current value. Sentence case and no tracking (the uppercase rule). */
  .modes{display:flex;gap:2px;padding:2px;margin-left:var(--space-3);border:1px solid var(--border);border-radius:var(--r-pill);background:var(--sunken)}
  .modes .mode{display:inline-flex;align-items:center;gap:.3rem;padding:.24rem .7rem;border-radius:var(--r-pill);font-size:var(--text-sm);font-weight:500;color:var(--text-2);text-decoration:none;white-space:nowrap;transition:background var(--motion-fast) var(--ease),color var(--motion-fast) var(--ease)}
  .modes .mode:hover{color:var(--text-1);text-decoration:none}
  .modes .mode.active{background:var(--raised);color:var(--text-1);box-shadow:var(--shadow-1)}
  /* The sidebar being open is the usual state, not a pressed button. */
  .topbar .navigation-toggle[aria-expanded="true"]:not(:hover){background:transparent}
  /* 2026-12-30 — one square for every icon in the bar, close enough to read as
     one group. The words are the names and the tooltips. */
  .topbar :global(.btn.icon-only){width:var(--control-min-h);height:var(--control-min-h);padding:0;border-radius:var(--r-md);color:var(--text-2)}
  .topbar :global(.btn.icon-only:hover),.topbar :global(.btn.icon-only[aria-expanded="true"]:not(.navigation-toggle)){color:var(--text-1);background:var(--control-fill-hover)}
  /* The resting state is neutral. Colour arrives only when something
     is actually waiting on the owner, which is what makes it mean anything. */
  /* Colour because something is actually wrong, and words beside it so the
     colour is never the only signal. The words drop on narrow bars; the name
     and tooltip keep them. */
  .backup-reminder{display:flex;align-items:flex-start;gap:.5rem;padding:.55rem .65rem;margin:0 0 .4rem;border:1px solid var(--warn-border);border-radius:var(--r-md);color:var(--text-1);text-decoration:none}
  .backup-reminder:hover{background:var(--surface-raised)}
  .backup-reminder :global(svg){color:var(--warning);flex-shrink:0;margin-top:.1rem}
  .backup-reminder span{display:flex;flex-direction:column;gap:.1rem;font-size:var(--text-sm)}
  .bell-wrap{position:relative}
  .bell{position:relative}
  .more-button{position:relative}
  @media (max-width:40rem){.more-button :global(svg){stroke-width:3}}
  .more-mark{position:absolute;top:9px;right:9px;width:.55rem;height:.55rem;border-radius:var(--r-pill);background:var(--warn);box-shadow:0 0 0 2px var(--surface)}
  .unread-count{position:absolute;top:-2px;right:-2px}
  .panel-backdrop{position:fixed;inset:0;z-index:var(--z-popover);border:0;background:transparent;cursor:default}
  /* Measured from the middle of the bar, so it opens below the bar, not over it. */
  .panel{--menu-origin:top right;position:absolute;right:0;top:calc(50% + var(--topbar-h) / 2 + 4px);z-index:var(--z-popover-panel);width:min(21rem,86vw);border:1px solid var(--border);border-radius:var(--r-md);background:var(--raised);box-shadow:var(--shadow-2);padding:var(--space-3)}
  .panel-head{display:flex;align-items:center;justify-content:space-between;gap:var(--space-2);margin-bottom:var(--space-2)}
  .panel-empty{color:var(--text-3);font-size:var(--text-sm);margin:0}
  .panel-error{color:var(--danger);font-size:var(--text-sm);margin:0 0 var(--space-2);overflow-wrap:anywhere}
  .panel-history{display:block;margin-top:var(--space-3);font-size:var(--text-sm)}
  .panel ul{list-style:none;margin:0;padding:0;display:grid;gap:.5rem;max-height:19rem;overflow:auto}
  .panel li{display:grid;gap:.1rem;font-size:var(--text-sm);padding:.25rem .5rem;border-radius:var(--r-sm)}
  .panel li.unread{background:var(--accent-soft)}
  .panel li span{color:var(--text-2)}
  .panel li time{color:var(--text-3);font-size:var(--text-xs)}

  /* 2026-12-14 sweep — narrow, the title gives its room to the controls but
     stays the page's heading: display:none took the only h1 away from screen
     readers on every page. The three work modes fall back to their icons
     (each link keeps its name) so that room is enough to read the title. */
  @media (max-width: 860px) { .mode-label { display: none; } .modes { margin-left: 0; } }
  /* 2026-12-30 — a touch screen has no hover to bring the button up. */
  @media (hover: none) { .navigation-reveal-zone[data-navigation-open="false"] .navigation-toggle { opacity: 1; } }
  /* A finger needs the same height here as on the buttons beside it. */
  @media (pointer: coarse) { .modes .mode { min-width: 44px; min-height: 44px; justify-content: center; } .modes { padding-block: 0; } }
  /* A small phone on its side: STOP's count already says what is running, and
     the line beside it cut the title. */
  @media (max-width: 47.9rem) { .status { display: none; } .controls { margin-left: auto; } }
  /* Where the line is shown, it gives way and the title does not. */
  @media (min-width: 48rem) { .page-id:not(.quiet) { flex-shrink: 0; } }
  /* A phone held upright: the work modes are in the sidebar, and STOP says how
     much is running, so those two give their room. STOP never leaves the bar. */
  @media (max-width: 40rem) {
    .topbar { padding: 0 var(--space-3); gap: var(--space-2); }
    .navigation-reveal-zone { margin-left: -.4rem; flex-shrink: 0; }
    .page-id { flex: 1 1 0; }
    .modes, .status, .cluster-rule { display: none; }
    .controls { gap: 0; margin-left: auto; }
    .runtime-cluster { gap: 0; margin-right: .25rem; }
    /* Four controls, so each is a full thumb wide. */
    .navigation-reveal-zone { width: 44px; height: 44px; }
    .unread-count { top: 2px; right: 2px; }
  }
  /* The narrowest phones: each icon gives 4px of width, not height, so the
     longest titles (Connections, Permissions) are still whole at 360px. */
  @media (max-width: 24.4rem) {
    .topbar { gap: var(--space-1); }
    .navigation-reveal-zone { width: 40px; }
    .topbar :global(.btn.icon-only) { width: 2.4rem; }
  }
  /* On a phone the bell is mid-bar, so its panel is set by the window. */
  @media (max-width: 40rem) { .panel { position: fixed; left: var(--space-3); right: var(--space-3); top: calc(var(--topbar-h) + 4px); width: auto; } }
  /* Never taller than the window under the bar: a phone on its side is short. */
  .panel { max-height: calc(100dvh - var(--topbar-h) - 1rem); overflow-y: auto; overscroll-behavior: contain; }
</style>
