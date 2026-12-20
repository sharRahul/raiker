<script lang="ts">
  import { onMount } from "svelte";
  import { requestNewConversation } from "../conversationStart";
  import { routeStateFromHash } from "../routeState";
  import { SESSION_ROUTE_CHANGED } from "../sessionRoute";
  import Icon from "./Icon.svelte";
  import { openPlaceInNewWindow } from "../desktopShell";
  import Logo from "./Logo.svelte";
  import { SIDEBAR_GROUPS, type NavGroup, type NavGroupId } from "../nav";
  import { activateModalDrawer, type DeactivateModalDrawer } from "../modalDrawer";
  import { api } from "../api";
  import { recentTurnStatus } from "../recentTurnStatus.svelte";
  import { recentChats, type RecentChat } from "../recentChats";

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
  // Item 14 — Design, Memory and Notes sit under "More" until opened once;
  // Approvals is reached from the bell (item 13), so it has no row.
  const FOLDED = new Set(["design", "memory", "notes"]);
  const HIDDEN = new Set(["approvals"]);
  const USED_KEY = "raiker.navigation.used";
  function readUsed(): string[] {
    try {
      const value: unknown = JSON.parse(localStorage.getItem(USED_KEY) ?? "[]");
      return Array.isArray(value) ? value.filter((id): id is string => typeof id === "string") : [];
    } catch { return []; }
  }
  let used = $state<string[]>(readUsed());
  let moreOpen = $state(false);
  $effect(() => {
    if (FOLDED.has(current) && !used.includes(current)) {
      used = [...used, current];
      try { localStorage.setItem(USED_KEY, JSON.stringify(used)); } catch { /* private mode */ }
    }
  });
  function shown(group: NavGroup) {
    return group.items.filter((item) => !HIDDEN.has(item.id) || current === item.id)
      .filter((item) => rail || !FOLDED.has(item.id) || used.includes(item.id) || current === item.id);
  }
  function folded(group: NavGroup) {
    return rail ? [] : group.items.filter((item) => FOLDED.has(item.id) && !used.includes(item.id) && current !== item.id);
  }
  // Recent conversations have their own selected-session state; Work has the full list.
  let chats = $state<RecentChat[]>([]);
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
  async function loadChats() {
    try {
      chats = recentChats(await api.workThreads(20));
    } catch {
      // Kept as last read: the rows are a shortcut, never the only way there.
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
  <a class="brand" href="#/home"><Logo size={26} label="" /><span class="brand-text"><span class="brand-name">raiker</span></span></a>

  <button type="button" class="new-chat" aria-label="New chat" title="New chat"
    onclick={() => { requestNewConversation("chat"); if (compact) closeNavigation(false); }}>
    <Icon name="plus" size="md" /><span>New chat</span>
  </button>

  <div class="navigation-sections">
    {#each SIDEBAR_GROUPS as group (group.id)}
      <section class="group">
        {#if group.collapsible}
          <button type="button" class="group-toggle" aria-label={group.label} aria-expanded={isOpen(group)} aria-controls={`navigation-group-${group.id}`} onclick={() => toggleGroup(group)}>
            <span>{group.label}</span><Icon name="chevron-right" size="sm" />
          </button>
        {:else}<p class="group-label sr-only">{group.label}</p>{/if}
        {#if isOpen(group)}
          <ul id={`navigation-group-${group.id}`}>
            {#each shown(group) as item (item.id)}
                <li><a href={`#/${item.id}`} class="nav-link" class:active={current === item.id}
                  aria-current={current === item.id ? "page" : undefined} aria-label={item.label} title={item.hint}
                  onclick={() => { if (compact) closeNavigation(false); }}>
                  <Icon name={item.icon} size="lg" filled={current === item.id} /><span>{item.label}</span>
                </a>
                </li>
            {/each}
            {#if folded(group).length > 0}
              <li>
                <button type="button" class="nav-link more-toggle" aria-expanded={moreOpen} onclick={() => (moreOpen = !moreOpen)}>
                  <Icon name="chevron-right" size="lg" /><span>More</span>
                </button>
              </li>
              {#if moreOpen}
                {#each folded(group) as item (item.id)}
                  <li><a href={`#/${item.id}`} class="nav-link" aria-label={item.label} title={item.hint}
                    onclick={() => { if (compact) closeNavigation(false); }}>
                    <Icon name={item.icon} size="lg" /><span>{item.label}</span>
                  </a></li>
                {/each}
              {/if}
            {/if}
          </ul>
        {/if}
      </section>
    {/each}
  </div>
  {#if !rail && chats.length > 0}
    <section class="recent-section" aria-labelledby="sidebar-recent-heading">
      <div class="recent-heading"><h2 id="sidebar-recent-heading">Recent chats</h2><a href="#/work?tab=threads">All chats</a></div>
      <ul class="recent-chats" aria-label="Recent chats">
        {#each chats as chat (chat.sessionId)}
          {@const status = recentTurnStatus.get(chat.sessionId)}
          {@const selected = (current === "new-chat" || current === "build") && activeSessionId === chat.sessionId}
          <li><a href={status?.turnId ? chat.href + "&turn=" + encodeURIComponent(status.turnId) : chat.href} class="recent-chat" class:active={selected}
            aria-current={selected ? "page" : undefined}
            title={chat.title} onclick={() => { if (compact) closeNavigation(false); }}><Icon name="chat" size="sm" /><span>{chat.title}{#if status}<small>{status.label}</small>{/if}</span></a>
            <!-- Pin beside: open this conversation next to the one on screen. -->
            <button type="button" class="open-beside" aria-label={`Open ${chat.title} beside`} title="Open beside"
              onclick={() => { window.dispatchEvent(new CustomEvent("raiker:open-beside", { detail: { sessionId: chat.sessionId } })); if (compact) closeNavigation(false); }}><Icon name="panel" size="sm" /></button>
            <button type="button" class="open-beside open-window" aria-label={`Open ${chat.title} in a new window`} title="Open in new window"
              onclick={() => openPlaceInNewWindow(chat.href)}><Icon name="fit" size="sm" /></button></li>
        {/each}
      </ul>
    </section>
  {/if}
</nav>

<style>
  .sidebar { width:var(--sidebar-w); flex-shrink:0; display:flex; flex-direction:column; min-height:0; overflow-y: auto; overflow-x:hidden; padding:var(--space-4) var(--space-3); border-right:1px solid var(--border); background:var(--sidebar-bg); position: relative; transition:width var(--motion-shell) var(--ease-shell),padding var(--motion-shell) var(--ease-shell),transform var(--motion-shell) var(--ease-shell); }

  /* Collapsed is a rail, not gone: the icons stay, the active row stays marked,
     and the labels are what the width buys you. Collapsing costs the words,
     never the navigation. */
  .sidebar.desktop-hidden { width:var(--sidebar-rail-w); padding-inline:var(--space-2); }
  .sidebar.desktop-hidden .brand-text,
  .sidebar.desktop-hidden .group-label,
  .sidebar.desktop-hidden .group-toggle,
  .sidebar.desktop-hidden .nav-link span { display:none; }
  .sidebar.desktop-hidden .brand { justify-content:center; padding-inline:0; }
  .sidebar.desktop-hidden .nav-link { justify-content:center; padding-inline:0; }
  .drawer-scrim,.drawer-close { display:none; }
  .brand { display:flex; align-items:center; gap:.6rem; padding:.25rem .5rem var(--space-3); text-decoration:none; }
  .brand:hover { text-decoration:none; }
  .brand-text { display:flex; flex-direction:column; line-height:1.15; }
  /* The brand should not rest on a letter-spaced wordmark. .45em was
     spacing the name out until it read as a logotype by force; the mark beside
     it is the identity. */
  /* QUI-V04 — the wordmark is lowercase "raiker" in Inter at a tuned weight. */
  .brand-name { font-weight:650; font-size:var(--text-lg); letter-spacing:-.01em; color:var(--text-1); }
  .navigation-sections { display:grid; gap:var(--space-2); }
  .group { position:relative; }
  .more-toggle { width:100%; border:0; background:transparent; text-align:left; cursor:pointer; }
  .more-toggle[aria-expanded="true"] :global(svg) { transform:rotate(90deg); }
  /* A navigation group label in caps at 2xs with .09em tracking is
     four typographic devices doing one job. Sentence case at xs, and the colour
     and weight are what separate it from the rows beneath. */
  .group-label,.group-toggle { width:100%; min-height:2rem; margin:0; padding:.35rem .55rem; color:var(--text-3); font-size:var(--text-xs); font-weight:650; letter-spacing:normal; }
  .group-toggle { display:grid; grid-template-columns:1fr auto auto; align-items:center; gap:.35rem; border:0; background:transparent; text-align:left; }
  .group-toggle:hover { background:var(--sunken); color:var(--text-1); }
  .group-toggle[aria-expanded="true"] :global(svg) { transform:rotate(90deg); }
  ul { list-style:none; margin:0; padding:0; display:grid; gap:2px; }
  .nav-link { display:flex; align-items:center; gap:.65rem; min-height:var(--nav-row-h); padding:0 .55rem; border-radius:var(--r-sm); color:var(--text-2); font-size:var(--text-md); font-weight:550; text-decoration:none; transition:background var(--motion-fast) var(--ease),color var(--motion-fast) var(--ease); }
  .nav-link:hover { background:var(--sunken); color:var(--text-1); text-decoration:none; }
  /* The current row carried five cues at once: a group bar in the
     gutter, a tinted background, accent text, a heavier weight, and the word
     "Current" beside the group name. Five ways of saying one thing is not
     emphasis, it is noise, and the row still had to be read to find out which
     one it was. Two remain, and they are the two that survive a rail with no
     labels: the tinted row, and the filled glyph. */
  .nav-link.active { background:var(--nav-selected); color:var(--text-1); }
  /* QUI-C06 — quieter than the destinations above them: indented under Chat,
     one line each, the title cut with an ellipsis and whole in its tooltip. */
  /* Grid items size to their content unless told otherwise, which let a long
     title push its row past the sidebar's edge (found live, RT-QUI-04). */
  ul, li { min-width:0; }
  .new-chat { display:flex; align-items:center; gap:.65rem; width:100%; min-height:var(--nav-row-h); margin:var(--space-2) 0 var(--space-4); padding:0 .55rem; border:1px solid var(--border); border-radius:var(--r-sm); background:var(--surface); color:var(--text-1); font:inherit; font-size:var(--text-sm); font-weight:600; cursor:pointer; }
  .new-chat:hover { background:var(--sunken); border-color:var(--accent-border); }
  .sidebar.desktop-hidden .new-chat { justify-content:center; padding-inline:0; }
  .sidebar.desktop-hidden .new-chat span { display:none; }
  .recent-section { margin-top:var(--space-5); min-width:0; }
  .recent-heading { display:flex; align-items:center; justify-content:space-between; gap:var(--space-2); padding:0 .55rem var(--space-2); }
  .recent-heading h2 { margin:0; color:var(--text-3); font-size:var(--text-xs); font-weight:600; }
  .recent-heading a { color:var(--text-3); font-size:var(--text-xs); text-decoration:none; }
  .recent-heading a:hover { color:var(--text-1); text-decoration:underline; }
  .recent-chats { margin:0; gap:2px; }
  .recent-chats li { position:relative; }
  .recent-chats li .recent-chat { padding-right:3.6rem; }
  .open-window { right:1.85rem; }
  .open-beside { position:absolute; right:.25rem; top:50%; transform:translateY(-50%); display:inline-flex; padding:.25rem; border:0; border-radius:var(--r-sm); background:none; color:var(--text-3); cursor:pointer; opacity:0; }
  .recent-chats li:hover .open-beside, .open-beside:focus-visible { opacity:1; }
  .open-beside:hover { background:var(--sunken); color:var(--text-1); }
  .recent-chat small { display:block; color:var(--text-3); font-size:var(--text-xs); }
  .recent-chat.active { background:var(--nav-selected); color:var(--text-1); }
  .recent-chat span { min-width:0; overflow:hidden; text-overflow:ellipsis; }
  .recent-chat :global(svg) { flex-shrink:0; }
  .recent-chat { display:flex; align-items:center; gap:.55rem; min-height:2.25rem; padding:.35rem .55rem; border-radius:var(--r-sm); color:var(--text-3); font-size:var(--text-sm); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; text-decoration:none; }
  .recent-chat:hover { background:var(--sunken); color:var(--text-1); text-decoration:none; }
  @media (max-width:1023px) {
    .drawer-scrim { display:block; position:fixed; inset:0; z-index:var(--z-scrim); border:0; background:var(--overlay); }
    .sidebar,.sidebar.desktop-hidden { position:fixed; inset:0 auto 0 0; z-index:var(--z-modal); width:min(19rem,84vw); padding:var(--space-4) var(--space-3); border-right-width:1px; transform:translateX(-105%); box-shadow:var(--shadow-2); }
    .sidebar.open { transform:translateX(0); }
    .drawer-close { display:inline-flex; align-self:flex-end; }
  }
</style>
