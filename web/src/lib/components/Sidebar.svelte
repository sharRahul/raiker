<script lang="ts">
  import { t } from "../i18n.svelte";
  import { onMount, tick, untrack } from "svelte";
  import { requestNewConversation } from "../conversationStart";
  import { routeStateFromHash } from "../routeState";
  import { SESSION_ROUTE_CHANGED } from "../sessionRoute";
  import Icon from "./Icon.svelte";
  import { openPlaceInNewWindow } from "../desktopShell";
  import Logo from "./Logo.svelte";
  import { PHONE_SIDEBAR_ITEMS, SIDEBAR_GROUPS, type NavGroup, type NavGroupId } from "../nav";
  import { activateModalDrawer, type DeactivateModalDrawer } from "../modalDrawer";
  import { api } from "../api";
  import { recentTurnStatus } from "../recentTurnStatus.svelte";
  import { sidebarChats, type RecentChat } from "../recentChats";
  import { pendingApprovals, pendingFor, waitingWords } from "../pendingApprovals.svelte";
  import { failure } from "../errorCopy";
  import { showToast } from "../toast.svelte";

  import { isPhone } from "../phone.svelte";

  const phone = $derived(isPhone());
  const groups = $derived<NavGroup[]>(
    phone ? [{ id: "core", label: "Work", collapsible: false, items: PHONE_SIDEBAR_ITEMS }] : SIDEBAR_GROUPS,
  );
  const waiting = $derived((pendingApprovals.items ?? []).filter((item) => !item.is_expired).length);
  /** Approvals has a row on a phone, and says how many wait there. */
  const rowName = (item: { id: string; label: string }) =>
    item.id === "approvals" && waiting > 0 ? `${t(item.label)} (${waiting} waiting on you)` : t(item.label);

  const STORAGE_KEY = "raiker.navigation.groups";
  const COLLAPSIBLE_IDS = new Set<NavGroupId>(["knowledge"]);

  let { current, desktopOpen = true, drawerOpen = false, compact = false, returnFocusTo = null,
    backgroundElement = undefined, onDrawerClose = () => {} }: {
    current: string; desktopOpen?: boolean; drawerOpen?: boolean; compact?: boolean;
    returnFocusTo?: HTMLElement | null; backgroundElement?: HTMLElement; onDrawerClose?: () => void;
  } = $props();

  function readExpanded(): NavGroupId[] {
    const defaults: NavGroupId[] = ["knowledge", "manage", "observe", "support"];
    if (typeof localStorage === "undefined") return defaults;
    try {
      const saved = localStorage.getItem(STORAGE_KEY);
      if (saved === null) return defaults;
      const value: unknown = JSON.parse(saved);
      return Array.isArray(value)
        ? value.filter((id): id is NavGroupId => typeof id === "string" && COLLAPSIBLE_IDS.has(id as NavGroupId))
        : [];
    } catch { return []; }
  }

  let expanded = $state<NavGroupId[]>(readExpanded());
  let navigationElement = $state<HTMLElement>();
  let deactivate: DeactivateModalDrawer | null = null;
  const activeGroup = $derived(SIDEBAR_GROUPS.find((group) => group.items.some((item) => item.id === current)));

  /** True while the desktop sidebar is showing only icons. */
  const rail = $derived(!compact && !desktopOpen);
  function isOpen(group: NavGroup): boolean {
    // A rail hides the group headers, so a folded group would hide its icons
    // with nothing left to unfold it. Everything is open at rail width.
    if (rail) return true;
    return !group.collapsible || activeGroup?.id === group.id || expanded.includes(group.id);
  }
  function toggleGroup(group: NavGroup) {
    if (!group.collapsible || activeGroup?.id === group.id) return;
    expanded = expanded.includes(group.id) ? expanded.filter((id) => id !== group.id) : [...expanded, group.id];
    localStorage.setItem(STORAGE_KEY, JSON.stringify(expanded));
  }
  // Every destination is drawn. Folding three of them under a second "More" hid
  // them until first use and shared a name with the top bar's More.
  // Approvals is reached from the bell (item 13), so it has no row.
  const HIDDEN = new Set(["approvals"]);
  function shown(group: NavGroup) {
    if (phone) return group.items;
    return group.items.filter((item) => !HIDDEN.has(item.id) || current === item.id);
  }
  // Recent conversations have their own selected-session state; Work has the full list.
  let chats = $state<{ pinned: RecentChat[]; recent: RecentChat[] }>({ pinned: [], recent: [] });
  const chatGroups = $derived([
    { id: "pinned", label: "Pinned chats", chats: chats.pinned },
    { id: "recent", label: "Recent chats", chats: chats.recent },
  ].filter((group) => group.chats.length > 0));
  let activeSessionId = $state<string | null>(null);
  onMount(() => {
    const sync = () => { activeSessionId = routeStateFromHash(window.location.hash).sessionId; };
    sync();
    window.addEventListener("hashchange", sync);
    window.addEventListener(SESSION_ROUTE_CHANGED, sync);
    return () => {
      window.removeEventListener("hashchange", sync);
      window.removeEventListener(SESSION_ROUTE_CHANGED, sync);
    };
  });
  /** Pinned threads come first from the server, so this leaves room for recent ones. */
  const CHATS_READ = 50;
  let chatsSeq = 0;
  async function loadChats() {
    const seq = ++chatsSeq;
    try {
      const threads = await api.workThreads(CHATS_READ);
      if (seq === chatsSeq) chats = sidebarChats(threads);
    } catch {
      // Kept as last read: the rows are a shortcut, never the only way there.
    }
  }
  // A turn another window started is known only from the list itself. The shell
  // already reads the approvals queue, so the list follows that read, and only
  // while a listed turn runs or what waits has changed.
  let waitingKey: string | null = null;
  $effect(() => {
    if (pendingApprovals.reads === 0) return;
    const key = (pendingApprovals.items ?? []).map((item) => item.approval_id).join();
    const moved = waitingKey !== null && waitingKey !== key;
    waitingKey = key;
    untrack(() => {
      if (moved || [...chats.pinned, ...chats.recent].some((chat) => chat.running)) void loadChats();
    });
  });
  type ChatState = { kind: "running" | "waiting" | "failed"; label: string; turnId?: string | null };
  /** What waits on the owner wins over what runs: it is the one they can move. */
  function chatState(chat: RecentChat): ChatState | null {
    const approval = pendingFor(chat.sessionId);
    if (approval) return { kind: "waiting", label: waitingWords(approval), turnId: approval.turn_id };
    const seen = recentTurnStatus.get(chat.sessionId);
    if (seen) return { ...seen, kind: seen.label === "Running" ? "running" : seen.label === "Failed" ? "failed" : "waiting" };
    return chat.running ? { kind: "running", label: "Running" } : null;
  }
  const STATE_ICON = { running: "play", waiting: "hand", failed: "warning" } as const;
  let pinning = $state<string | null>(null);
  async function togglePin(chat: RecentChat) {
    if (pinning !== null) return;
    pinning = chat.sessionId;
    try {
      await api.setSessionPinned(chat.sessionId, !chat.pinned);
      await loadChats();
      // The row moves to the other list, which would drop the keyboard's place.
      await tick();
      [...(navigationElement?.querySelectorAll<HTMLElement>("[data-pin]") ?? [])]
        .find((button) => button.dataset.pin === chat.sessionId)?.focus();
    } catch (error) {
      showToast(failure(chat.pinned ? "The chat was not unpinned" : "The chat was not pinned", "Nothing changed.", "Try again.", error), "error");
    } finally {
      pinning = null;
    }
  }
  $effect(() => {
    void current;
    void loadChats();
  });
  $effect(() => {
    const refresh = () => void loadChats();
    window.addEventListener("raiker:chats-changed", refresh);
    return () => window.removeEventListener("raiker:chats-changed", refresh);
  });
  // Folding to the rail fades the recent chats out before they go.
  let recentsShown = $state(false);
  $effect(() => {
    if (!rail) { recentsShown = true; return; }
    const timer = window.setTimeout(() => (recentsShown = false), 120);
    return () => window.clearTimeout(timer);
  });
  function closeNavigation(restoreFocus = true) {
    deactivate?.(restoreFocus); deactivate = null; onDrawerClose();
  }

  $effect(() => {
    if (!compact || !drawerOpen || navigationElement === undefined) return;
    deactivate = activateModalDrawer({ id: "navigation", container: navigationElement, returnFocusTo,
      backgroundElements: backgroundElement === undefined ? [] : [backgroundElement], onDismiss: () => closeNavigation(true) });
    return () => { deactivate?.(false); deactivate = null; };
  });
</script>

{#if compact && drawerOpen}<button type="button" class="drawer-scrim" aria-label="Close navigation" onclick={() => closeNavigation()}></button>{/if}

<!-- A collapsed rail is on screen and clickable, so only the closed mobile
     drawer is `inert`/`aria-hidden`. -->
<nav id="all-navigation" class="sidebar" class:open={drawerOpen} class:desktop-hidden={!compact && !desktopOpen}
  aria-label="All navigation" aria-hidden={compact && !drawerOpen ? "true" : undefined}
  inert={compact && !drawerOpen} bind:this={navigationElement}>
  <button type="button" class="drawer-close btn btn-ghost" onclick={() => closeNavigation()}>Close</button>
  <a class="brand" href="#/home" aria-label="raiker home"><Logo size={26} label="" /><span class="brand-text"><span class="brand-name">raiker</span></span></a>

  <button type="button" class="new-chat" aria-label="New chat" title="New chat"
    onclick={() => { requestNewConversation("chat"); if (compact) closeNavigation(false); }}>
    <Icon name="plus" size="md" /><span>New chat</span>
  </button>

  <div class="navigation-sections">
    {#each groups as group (group.id)}
      <section class="group">
        {#if group.collapsible}
          <button type="button" class="group-toggle" aria-label={t(group.label)} aria-expanded={isOpen(group)} aria-controls={`navigation-group-${group.id}`} onclick={() => toggleGroup(group)}>
            <span>{t(group.label)}</span><Icon name="chevron-right" size="sm" />
          </button>
        {:else}<p class="group-label sr-only">{t(group.label)}</p>{/if}
        {#if isOpen(group)}
          <ul id={`navigation-group-${group.id}`}>
            {#each shown(group) as item (item.id)}
                <li><a href={`#/${item.id}`} class="nav-link" class:active={current === item.id}
                  aria-current={current === item.id ? "page" : undefined} aria-label={rowName(item)} title={t(item.hint)}
                  onclick={() => { if (compact) closeNavigation(false); }}>
                  <Icon name={item.icon} size="lg" filled={current === item.id} /><span>{t(item.label)}</span>{#if item.id === "approvals" && waiting > 0}<b class="badge badge-count tone-solid row-count">{waiting}</b>{/if}
                </a>
                </li>
            {/each}
          </ul>
        {/if}
      </section>
    {/each}
  </div>
  {#if recentsShown && chatGroups.length > 0}
    <div class="recent-section" inert={rail}>
      {#each chatGroups as group, index (group.id)}
        <div class="recent-heading"><h2>{group.label}</h2>{#if index === 0}<a href="#/work?tab=threads">All chats</a>{/if}</div>
        <ul class="recent-chats" aria-label={group.label}>
          {#each group.chats as chat (chat.sessionId)}
            {@const state = chatState(chat)}
            {@const selected = (current === "new-chat" || current === "build") && activeSessionId === chat.sessionId}
            <li><a href={state?.turnId ? chat.href + "&turn=" + encodeURIComponent(state.turnId) : chat.href} class="recent-chat" class:active={selected}
              aria-current={selected ? "page" : undefined} data-state={state?.kind}
              title={chat.title} onclick={() => { if (compact) closeNavigation(false); }}><Icon name={state ? STATE_ICON[state.kind] : "chat"} size="sm" /><span>{chat.title}{#if state}<small>{state.label}</small>{/if}</span></a>
              <span class="row-tools">
                <button type="button" class="row-tool" data-pin={chat.sessionId}
                  aria-label={`${chat.pinned ? "Unpin" : "Pin"} ${chat.title}`} title={chat.pinned ? "Unpin" : "Pin"}
                  onclick={() => void togglePin(chat)}><Icon name="pin" size="sm" filled={chat.pinned} /></button>
                <!-- Open this conversation next to the one on screen. -->
                {#if !phone}
                <button type="button" class="row-tool" aria-label={`Open ${chat.title} beside`} title="Open beside"
                  onclick={() => { window.dispatchEvent(new CustomEvent("raiker:open-beside", { detail: { sessionId: chat.sessionId } })); if (compact) closeNavigation(false); }}><Icon name="panel" size="sm" /></button>
                <button type="button" class="row-tool new-window" aria-label={`Open ${chat.title} in a new window`} title="Open in new window"
                  onclick={() => openPlaceInNewWindow(chat.href)}><Icon name="fit" size="sm" /></button>
                {/if}
              </span></li>
          {/each}
        </ul>
      {/each}
    </div>
  {/if}
</nav>

<style>
  .sidebar { width:var(--sidebar-w); flex-shrink:0; display:flex; flex-direction:column; min-height:0; overflow-y: auto; overflow-x:hidden; padding:var(--space-4) var(--space-3); border-right:1px solid var(--border); background:var(--sidebar-bg); position: relative; transition:width var(--motion-shell) var(--ease-shell),padding var(--motion-shell) var(--ease-shell),transform var(--motion-shell) var(--ease-shell); }

  /* Collapsed is a rail, not gone: the icons stay, the active row stays marked,
     and the labels are what the width buys you. Collapsing costs the words,
     never the navigation. */
  .sidebar.desktop-hidden { width:var(--sidebar-rail-w); padding-inline:var(--space-2); }
  .sidebar.desktop-hidden .group-label,
  .sidebar.desktop-hidden .group-toggle { display:none; }
  /* The words fade while the width closes over them, and the icons keep their
     place, so nothing in the rail jumps. */
  .brand-text, .nav-link span, .new-chat span, .recent-section { transition:opacity var(--motion-fast) var(--ease); }
  .sidebar.desktop-hidden :is(.brand-text, .nav-link span, .new-chat span, .recent-section) { opacity:0; }
  .brand, .nav-link, .new-chat { overflow:hidden; white-space:nowrap; }
  /* On a phone held sideways the list scrolls; these two keep their height. */
  .brand, .new-chat { flex-shrink:0; }
  .brand :global(svg), .nav-link :global(svg), .new-chat :global(svg) { flex-shrink:0; }
  .sidebar.desktop-hidden .brand { padding-inline:.7rem 0; }
  .sidebar.desktop-hidden .nav-link { padding-inline:.875rem 0; }
  .drawer-scrim,.drawer-close { display:none; }
  .brand { display:flex; align-items:center; gap:.6rem; padding:.25rem .5rem var(--space-3); text-decoration:none; }
  .brand:hover { text-decoration:none; }
  .brand-text { display:flex; flex-direction:column; line-height:1.15; }
  /* The brand should not rest on a letter-spaced wordmark. .45em was
     spacing the name out until it read as a logotype by force; the mark beside
     it is the identity. */
  /* The wordmark is lowercase "raiker" in Inter at a tuned weight. */
  .brand-name { font-weight:600; font-size:var(--text-lg); letter-spacing:-.01em; color:var(--text-1); }
  .navigation-sections { display:grid; gap:var(--space-2); }
  .group { position:relative; }
  /* A navigation group label in caps at 2xs with .09em tracking is
     four typographic devices doing one job. Sentence case at xs, and the colour
     and weight are what separate it from the rows beneath. */
  .group-label,.group-toggle { width:100%; min-height:2rem; margin:0; padding:.35rem .55rem; color:var(--text-3); font-size:var(--text-xs); font-weight:500; letter-spacing:normal; }
  .group-toggle { display:grid; grid-template-columns:1fr auto auto; align-items:center; gap:.35rem; border:0; background:transparent; text-align:left; }
  .group-toggle:hover { background:var(--sunken); color:var(--text-1); }
  .group-toggle[aria-expanded="true"] :global(svg) { transform:rotate(90deg); }
  ul { list-style:none; margin:0; padding:0; display:grid; gap:2px; }
  .nav-link { display:flex; align-items:center; gap:.65rem; min-height:var(--nav-row-h); padding:0 .55rem; border-radius:var(--r-sm); color:var(--text-2); font-size:var(--text-md); font-weight:500; text-decoration:none; transition:background var(--motion-fast) var(--ease),color var(--motion-fast) var(--ease); }
  .nav-link:hover { background:var(--sunken); color:var(--text-1); text-decoration:none; }
  /* The current row carried five cues at once: a group bar in the
     gutter, a tinted background, accent text, a heavier weight, and the word
     "Current" beside the group name. Five ways of saying one thing is not
     emphasis, it is noise, and the row still had to be read to find out which
     one it was. Two remain, and they are the two that survive a rail with no
     labels: the tinted row, and the filled glyph. */
  .nav-link.active { background:var(--nav-selected); color:var(--text-1); }
  /* Quieter than the destinations above them: indented under Chat,
     one line each, the title cut with an ellipsis and whole in its tooltip. */
  /* Grid items size to their content unless told otherwise, which let a long
     title push its row past the sidebar's edge. */
  ul, li { min-width:0; }
  .new-chat { display:flex; align-items:center; gap:.65rem; width:100%; min-height:var(--nav-row-h); margin:var(--space-2) 0 var(--space-4); padding:0 .55rem; border:1px solid transparent; border-radius:var(--r-sm); background:var(--control-fill); color:var(--text-1); font:inherit; font-size:var(--text-sm); font-weight:500; cursor:pointer; }
  .new-chat:hover { background:var(--control-fill-hover); }
  .sidebar.desktop-hidden .new-chat { padding-inline:.875rem 0; }
  .recent-section { margin-top:var(--space-5); min-width:0; }
  .recent-heading { display:flex; align-items:center; justify-content:space-between; gap:var(--space-2); padding:0 .55rem var(--space-2); }
  .recent-heading h2 { margin:0; color:var(--text-3); font-size:var(--text-xs); font-weight:500; }
  .recent-heading a { color:var(--text-3); font-size:var(--text-xs); text-decoration:none; }
  .recent-heading a:hover { color:var(--text-1); text-decoration:underline; }
  .recent-chats { margin:0; gap:2px; }
  .recent-chats li { position:relative; }
  .recent-chats + .recent-heading { padding-top:var(--space-3); }
  /* The tools take room from the title only while they are shown. */
  .row-count { margin-left:auto; }
  .row-tools { position:absolute; right:.25rem; top:50%; transform:translateY(-50%); display:flex; opacity:0; }
  .row-tool { display:inline-flex; padding:.25rem; border:0; border-radius:var(--r-sm); background:none; color:var(--text-3); cursor:pointer; }
  .row-tool:hover { background:var(--sunken); color:var(--text-1); }
  .recent-chats li:hover .row-tools, .recent-chats li:focus-within .row-tools { opacity:1; }
  .recent-chats li:hover .recent-chat, .recent-chats li:focus-within .recent-chat { padding-right:5.25rem; }
  @media (hover:none) {
    .row-tools { opacity:1; }
    .recent-chats li .recent-chat { padding-right:5.25rem; }
  }
  /* A finger needs 44px each, and three of those left no room for the title.
     A new window is a pointer's control; "beside" has its own button for it. */
  @media (pointer:coarse) {
    .row-tool { min-width:44px; min-height:44px; align-items:center; justify-content:center; }
    .row-tool.new-window { display:none; }
    .recent-chats li .recent-chat { min-height:44px; padding-right:calc(.25rem + 88px); }
  }
  .recent-chat[data-state="running"] :global(svg) { color:var(--accent); }
  .recent-chat[data-state="waiting"] :global(svg) { color:var(--warn); }
  .recent-chat[data-state="waiting"] small { color:var(--warn-text); }
  .recent-chat[data-state="failed"] :global(svg) { color:var(--danger); }
  .recent-chat small { display:block; color:var(--text-3); font-size:var(--text-xs); }
  .recent-chat.active { background:var(--nav-selected); color:var(--text-1); }
  .recent-chat span { min-width:0; overflow:hidden; text-overflow:ellipsis; }
  .recent-chat :global(svg) { flex-shrink:0; }
  .recent-chat { display:flex; align-items:center; gap:.55rem; min-height:2.25rem; padding:.35rem .55rem; border-radius:var(--r-sm); color:var(--text-3); font-size:var(--text-sm); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; text-decoration:none; }
  .recent-chat:hover { background:var(--sunken); color:var(--text-1); text-decoration:none; }
  @media (max-width:1023px) {
    /* Not `fixed`: the shell never scrolls, and iPhones tint the strip behind
       the clock from a fixed layer at the top, then keep it after it closes. */
    .drawer-scrim { display:block; position:absolute; inset:0; z-index:var(--z-scrim); border:0; background:var(--overlay); }
    .sidebar,.sidebar.desktop-hidden { position:absolute; inset:0 auto 0 0; z-index:var(--z-modal); width:min(19rem,84vw); padding:var(--space-4) var(--space-3); border-right-width:1px; transform:translateX(-105%); box-shadow:var(--shadow-2); }
    .sidebar.open { transform:translateX(0); }
    .drawer-close { display:inline-flex; align-self:flex-end; }
  }
</style>
