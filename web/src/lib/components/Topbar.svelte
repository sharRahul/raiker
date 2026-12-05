<script lang="ts">
  import { onMount } from "svelte";
  import type { Notification as RaikerNotification } from "../apiTypes";
  import { NOTICES_CHANGED, NOTICE_RECORD, announceNoticesChanged, noticeJourney, noticeActionLabel } from "../noticeDestination";
  import { failure } from "../errorCopy";
  import { api } from "../api";
  import { publishPendingApprovalCount, subscribeApprovalResolved } from "../approvalResume";
  import { relativeTime } from "../format";
  import Icon from "./Icon.svelte";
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
    /** QUI-L05 — opens the help panel on this page's article. */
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
      // QUI-P06 — an approval past its time limit can no longer be decided, so
      // it is not "waiting on you": it is a turn marked not done.
      const count = (await api.approvals("pending")).filter((item) => !item.is_expired).length;
      if (count !== pendingApprovals) publishPendingApprovalCount(count);
      pendingApprovals = count;
      // QUI-F11 — the desktop tray shows a dot while a decision waits.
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
  const unread = $derived(notifications.filter((n) => !n.read));
  // QUI-Q06 — icon-only controls carry their name as a tooltip too, in the
  // same words, so a pointer user learns what each one is without guessing.
  const approvalsLabel = $derived(
    pendingApprovals > 0 ? `Approvals (${pendingApprovals} waiting on you)` : "Approvals",
  );
  /** Unread notices plus the standing backup reminder, which lives in this panel. */
  const attentionCount = $derived(unread.length + (backupNote !== null ? 1 : 0));
  const notificationsLabel = $derived(
    attentionCount > 0 ? `Notifications (${attentionCount} unread)` : "Notifications",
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
    // QUI-P05 — the count was read once, on mount, so a decision made in Chat,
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
    // BUG-309 — the dock marks a notice read when the page shows its subject.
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

<header class="topbar" class:compact={compactNavigation}>
  <!-- On desktop this collapses to a rail rather than hiding: the icons stay,
       so "Hide"/"Show" described a behaviour the control no longer has. -->
  <div class="navigation-reveal-zone" data-navigation-open={navigationOpen}>
    <button
      type="button"
      class="btn btn-ghost navigation-toggle"
      aria-label={compactNavigation ? (navigationOpen ? "Close navigation" : "Open navigation") : (navigationOpen ? "Collapse navigation" : "Expand navigation")}
      aria-controls="all-navigation"
      aria-expanded={navigationOpen}
      onclick={(event) => onNavigationToggle(event.currentTarget)}
    ><Icon name="panel" size="md" /></button>
  </div>
  <!-- Desktop uses the persistent sidebar; compact windows keep a mode switch
       while navigation is behind the drawer. -->
  <div class="page-id" class:quiet={quietHeader && compactNavigation}>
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
    {#if connecting}<span class="pill">Connecting…</span>{/if}
    <!-- QUI-F04 — what is running, from every page; absent when nothing is. -->
    <LiveWorkLine />
  </div>
  <div class="controls">
    <button
      type="button"
      class="btn btn-ghost palette-button"
      aria-label={`Search and commands (${shortcutSpoken("mod", "K")})`}
      title={`Search and commands (${shortcutLabel("mod", "K")})`}
      onclick={onOpenPalette}
    ><Icon name="search" size="md" /><kbd class="palette-key" aria-hidden="true"
      >{shortcutLabel("mod", "K")}</kbd></button>
    <button
      type="button"
      class="btn btn-ghost help-button"
      aria-label="Help"
      title="Help"
      onclick={onOpenHelp}
    ><Icon name="help" size="md" /></button>
    <a
      href="#/approvals"
      class="btn btn-ghost approvals-link"
      class:waiting={pendingApprovals > 0}
      aria-label={approvalsLabel}
      title={approvalsLabel}
    >
      <Icon name="approvals" size="md" />
      {#if pendingApprovals > 0}<span class="approval-count">{pendingApprovals}</span>{/if}
    </a>
    <div class="bell-wrap">
      <button
        type="button"
        class="btn btn-ghost bell"
        aria-label={notificationsLabel}
        title={notificationsLabel}
        aria-expanded={panelOpen}
        onclick={togglePanel}
        bind:this={notificationTrigger}
      >
        <Icon name="bell" size="md" />
        {#if attentionCount > 0}<span class="unread-count">{attentionCount}</span>{/if}
      </button>
      {#if panelOpen}
        <button
          type="button"
          class="panel-backdrop"
          aria-label="Close notifications"
          tabindex="-1"
          onclick={closePanel}
        ></button>
        <section class="panel" aria-label="Notification panel">
          <div class="panel-head">
            <strong>Notifications</strong>
            {#if unread.length > 0}
              <button type="button" class="btn btn-ghost btn-sm" onclick={markAllRead} disabled={marking}>
                {marking ? "Marking…" : "Mark all read"}
              </button>
            {/if}
          </div>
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
          {:else if notificationsLoaded && notifications.length === 0 && !notificationsError && backupNote === null}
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
    <!-- Owner decision, 2026-11-06: use the settings cog for this dropdown.
         Its destinations and keyboard behavior remain owned by the launcher. -->
    <button
      type="button"
      class="btn btn-ghost"
      aria-label="More pages and settings"
      title="More pages and settings"
      aria-haspopup="dialog"
      onclick={(event) => onOpenAllPages(event.currentTarget)}
    ><Icon name="settings" size="md" /><span class="more-label" aria-hidden="true">More</span></button>
    <span class="cluster-rule" aria-hidden="true"></span>
    <div class="runtime-cluster">
      <HostControl />
      <StopSwitch />
    </div>
  </div>
</header>

<style>
  .more-label { margin-inline-start: var(--space-1); }
  @media (max-width: 1023px) { .more-label { display: none; } }
  .topbar{height:var(--topbar-h);display:flex;align-items:center;gap:var(--space-3);padding:0 var(--space-5);border-bottom:1px solid var(--border);background:var(--surface);flex-shrink:0}.navigation-reveal-zone{width:48px;height:48px;margin-left:-.75rem;display:grid;place-items:center}.navigation-toggle{transition:opacity var(--motion-shell) var(--ease-shell),background var(--motion-fast) var(--ease)}.navigation-reveal-zone[data-navigation-open="false"] .navigation-toggle{opacity:.28}.navigation-reveal-zone:hover .navigation-toggle,.navigation-toggle:focus-visible{opacity:1!important}.page-id{min-width:0}
  /* Visually hidden, not removed: the page keeps exactly one h1 and the
     document outline is unchanged. */
  .page-id.quiet{position:absolute;width:1px;height:1px;padding:0;margin:-1px;overflow:hidden;clip-path:inset(50%);white-space:nowrap;border:0}
  .page-title{font-size:var(--text-base);margin:0;line-height:1.2;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.status{display:flex;align-items:center;gap:.45rem;margin-left:auto;min-width:0;flex-shrink:1}.controls{flex-shrink:0}.pill{font-size:var(--text-xs);font-weight:600;padding:.18rem .6rem;border-radius:var(--r-pill);border:1px solid var(--neutral-border);background:var(--neutral-soft);color:var(--text-2)}.controls{display:flex;align-items:center;gap:.5rem}
  /* Navigation and attention on one side of the rule, where the
     workspace runs and how it is stopped on the other. */
  .cluster-rule{width:1px;height:1.35rem;background:var(--border);margin:0 .1rem;flex-shrink:0}
  .runtime-cluster{display:flex;align-items:center;gap:.5rem}
  /* A segmented control, not two links: the pair reads as one choice
     with a current value. Sentence case and no tracking (the uppercase rule). */
  .modes{display:flex;gap:2px;padding:2px;margin-left:var(--space-3);border:1px solid var(--border);border-radius:var(--r-pill);background:var(--sunken)}
  .modes .mode{display:inline-flex;align-items:center;gap:.3rem;padding:.24rem .7rem;border-radius:var(--r-pill);font-size:var(--text-sm);font-weight:600;color:var(--text-2);text-decoration:none;white-space:nowrap;transition:background var(--motion-fast) var(--ease),color var(--motion-fast) var(--ease)}
  .modes .mode:hover{color:var(--text-1);text-decoration:none}
  .modes .mode.active{background:var(--raised);color:var(--text-1);box-shadow:var(--shadow-1)}
  .palette-button{display:inline-flex;align-items:center;gap:.4rem}
  .palette-key{white-space:nowrap;font-family:var(--font-mono);font-size:var(--text-2xs);color:var(--text-3);border:1px solid var(--border);border-radius:var(--r-xs);padding:.05rem .3rem;background:var(--sunken)}
  /* The resting state is neutral. Colour arrives only when something
     is actually waiting on the owner, which is what makes it mean anything. */
  .approvals-link{position:relative;display:inline-grid;place-items:center;padding:.35rem .5rem}
  .approvals-link.waiting{color:var(--accent)}
  .approval-count{position:absolute;top:-2px;right:-2px;min-width:1rem;height:1rem;display:grid;place-items:center;font-size:var(--text-2xs);font-weight:700;border-radius:var(--r-pill);background:var(--accent);color:var(--text-inverse);padding:0 .2rem}
  /* Colour because something is actually wrong, and words beside it so the
     colour is never the only signal. The words drop on narrow bars; the name
     and tooltip keep them. */
  .backup-reminder{display:flex;align-items:flex-start;gap:.5rem;padding:.55rem .65rem;margin:0 0 .4rem;border:1px solid var(--warn-border);border-radius:var(--r-md);color:var(--text-1);text-decoration:none}
  .backup-reminder:hover{background:var(--surface-raised)}
  .backup-reminder :global(svg){color:var(--warning);flex-shrink:0;margin-top:.1rem}
  .backup-reminder span{display:flex;flex-direction:column;gap:.1rem;font-size:var(--text-sm)}
  .bell-wrap{position:relative}
  .bell{position:relative;padding:.35rem .5rem}
  .unread-count{position:absolute;top:-2px;right:-2px;min-width:1rem;height:1rem;display:grid;place-items:center;font-size:var(--text-2xs);font-weight:700;border-radius:var(--r-pill);background:var(--danger);color:var(--text-inverse);padding:0 .2rem}
  .panel-backdrop{position:fixed;inset:0;z-index:var(--z-popover);border:0;background:transparent;cursor:default}
  .panel{position:absolute;right:0;top:calc(100% + 6px);z-index:var(--z-popover-panel);width:min(21rem,86vw);border:1px solid var(--border);border-radius:var(--r-md);background:var(--raised);box-shadow:var(--shadow-2);padding:var(--space-3)}
  @media(max-width:720px){.panel{position:fixed;left:var(--space-3);right:var(--space-3);top:calc(var(--topbar-h) + 6px);width:auto}}
  .panel-head{display:flex;align-items:center;justify-content:space-between;gap:var(--space-2);margin-bottom:var(--space-2)}
  .panel-empty{color:var(--text-3);font-size:var(--text-sm);margin:0}
  .panel-error{color:var(--danger);font-size:var(--text-sm);margin:0 0 var(--space-2);overflow-wrap:anywhere}
  .panel-history{display:block;margin-top:var(--space-3);font-size:var(--text-sm)}
  .panel ul{list-style:none;margin:0;padding:0;display:grid;gap:.5rem;max-height:19rem;overflow:auto}
  .panel li{display:grid;gap:.1rem;font-size:var(--text-sm);padding:.25rem .5rem;border-radius:var(--r-sm)}
  .panel li.unread{background:var(--accent-soft)}
  .panel li span{color:var(--text-2)}
  .panel li time{color:var(--text-3);font-size:var(--text-xs)}
  @media(max-width:1100px){.palette-key{display:none}}

  @media(max-width:720px){
    .topbar{gap:var(--space-2);padding:0 var(--space-3)}
    .page-title{font-size:var(--text-md)}
    .status{display:none}
    .modes{margin-left:var(--space-2)}
    .modes .mode{padding:.24rem .6rem}
  }
  /* Below this the title and the mode switch compete for the same row; the
     title loses, because the mode switch is the only way back to the two
     surfaces the product is for. */
  @media(max-width:560px){.page-id{display:none}}
  /* At 375 the six controls plus the mode switch are wider than the bar, and
     the bar scrolls rather than the page — which is worse than either, because
     nothing tells you the rest is there. The palette button is the one to lose:
     it is a keyboard affordance (Ctrl/Cmd+K), there is no keyboard here, and
     everything it reaches is in the drawer and the gear's window. */
  @media(max-width:560px){.palette-button{display:none}}
  @media(max-width:480px){
    .modes .mode-label{display:none}
    .modes .mode{padding:.3rem .5rem}
    .cluster-rule{display:none}
  }
  @media(max-width:420px){.topbar{gap:0;padding:0 var(--space-2)}.navigation-reveal-zone{width:40px}.modes{margin-left:0}.controls{gap:0}}
  @media(max-width:720px){.navigation-reveal-zone{margin-left:-.5rem}}
</style>
