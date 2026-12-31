<script lang="ts">
  /**
   * Everything that is not the daily work, behind one control.
   *
   * Work that happens on a handful of days — connecting a provider, setting a
   * gate — is reached from here, not from permanent sidebar rows beside the
   * destinations an owner opens many times an hour. Only where a link is drawn
   * differs: deep links resolve, and `nav.ts` holds every destination in
   * `NAV_GROUPS` because `routeFromHash` resolves against it.
   *
   * Owner decision, 2026-11-06: the top-bar trigger is a settings cog.
   * This launcher still leads its Settings group with a direct Settings link.
   *
   * **UX-SETPOP-04 — grouped by what an owner comes to do.** Review, Connect,
   * Settings, then Diagnostics & help last, read from `PRODUCT_AREAS` on the
   * route registry rather than from which sidebar group a row used to sit in.
   *
   * **UX-SETPOP-02 — the palette finds; More lists.** This window had a search
   * box of its own beside the command palette's, two places answering "where is
   * that page" with different indexes. The palette already finds every page,
   * every Settings section and the commands beside them, so the box here opens
   * it, and More keeps what a list does better: stable groups and the places you
   * were a moment ago.
   */
  import { leaveSurface } from "../dialogMotion";
  import Icon from "./Icon.svelte";
  import { HUB_TABS, MORE_GROUPS, PHONE_MORE_ITEMS, navItem } from "../nav";
  import { hostSummary } from "../hostSummary.svelte";
  import { isPhone, onAnotherDevice } from "../phone.svelte";
  import { recentPages } from "../recentPages";
  import { listedSections, settingsSection } from "../settingsSections";
  import { shortcutLabel } from "../shortcutLabel";
  import { activateModalDrawer, type DeactivateModalDrawer } from "../modalDrawer";
  import type { IconName } from "../icons";

  let {
    open = false,
    current = "",
    returnFocusTo = null,
    onClose = () => {},
    onOpenPalette = () => {},
    onOpenHost = () => {},
    onOpenHelp = () => {},
  }: {
    open?: boolean;
    current?: string;
    returnFocusTo?: HTMLElement | null;
    onClose?: () => void;
    /** Hand page and setting search to the command palette. */
    onOpenPalette?: () => void;
    /** On a phone the host and help are rows here rather than buttons in the bar. */
    onOpenHost?: () => void;
    onOpenHelp?: () => void;
  } = $props();

  const phone = $derived(isPhone());
  const listed = listedSections(onAnotherDevice()).map((section) => section.id);

  let panel = $state<HTMLElement>();
  let deactivate: DeactivateModalDrawer | null = null;

  interface Row {
    href: string;
    id: string;
    label: string;
    icon: IconName;
  }

  /**
   * The groups, with Settings' own sections listed under Settings.
   *
   * `HUB_TABS.settings` is the rail's order and the only list allowed to
   * disagree with it, so each section is named and drawn as the rail names and
   * draws it. "Settings" itself is not a row in the group: the direct link leads
   * the group instead, because a bare row would open General while sitting above
   * a row that says General.
   */
  const groups = $derived(
    MORE_GROUPS.map((group) => ({
      id: group.id,
      label: group.label,
      items: [
        ...group.items
          .filter((item) => item.id !== "settings")
          .map<Row>((item) => ({ href: `#/${item.id}`, id: item.id, label: item.label, icon: item.icon })),
        ...(group.id === "settings"
          ? (HUB_TABS.settings ?? []).filter((section) => listed.includes(section)).map<Row>((section) => ({
              // `?tab=`, not `?section=`: `tabFromHash` reads `?tab=`, and a
              // deep link that lands on the wrong page looks exactly like one
              // that works.
              href: `#/settings?tab=${section}`,
              id: `settings-${section}`,
              label: settingsSection(section)?.label ?? section,
              icon: (settingsSection(section)?.icon ?? "settings") as IconName,
            }))
          : []),
      ],
    })),
  );

  /** Read when the window opens, so it reflects the visit that led here. */
  let recent = $state<Row[]>([]);
  const here = $derived(navItem(current));
  const shortcut = shortcutLabel("mod", "K");

  $effect(() => {
    if (!open || panel === undefined) return;
    recent = recentPages(current).map((item) => ({
      href: `#/${item.id}`,
      id: `recent-${item.id}`,
      label: item.label,
      icon: item.icon,
    }));
    deactivate = activateModalDrawer({
      id: "all-pages",
      container: panel,
      returnFocusTo,
      backgroundElements: [],
      // Escape closes like ✕ does: focus goes back to what opened it.
      onDismiss: close,
    });
    return () => {
      deactivate?.(false);
      deactivate = null;
    };
  });

  function close() {
    deactivate?.(true);
    deactivate = null;
    onClose();
  }

  /** Close without taking focus back, because what opens next wants it. */
  function handOver(next: () => void) {
    deactivate?.(false);
    deactivate = null;
    onClose();
    next();
  }

  function search() {
    handOver(onOpenPalette);
  }
</script>

{#if open}
  <button type="button" class="scrim modal-scrim" out:leaveSurface aria-label="Close" onclick={close}></button>
  <div class="panel modal-card" out:leaveSurface bind:this={panel} role="dialog" aria-modal="true" aria-labelledby="all-pages-h">
    <header>
      <div class="title">
        <h2 id="all-pages-h">More</h2>
        <p class="where">You are on <strong>{here.label}</strong></p>
      </div>
      <!-- FIXED-1409 — the ✕ every other panel and dialog closes with. -->
      <button type="button" class="btn btn-ghost btn-sm close" aria-label="Close" onclick={close}><Icon name="x" size="sm" /></button>
    </header>
    <button type="button" class="find" onclick={search}>
      <Icon name="search" size="sm" />
      <span>Find a page or setting</span>
      <kbd aria-hidden="true">{shortcut}</kbd>
    </button>
    {#if phone}
      <!-- One plain list: what the phone's menu leaves out, and what its bar did. -->
      <ul class="rows">
        <li><button type="button" class="row" onclick={() => handOver(onOpenHost)}>
          <Icon name="host" size="md" /><span class="label">Raiker host</span>
          {#if hostSummary.label}<span class={`badge state tone-${hostSummary.tone}`}>{hostSummary.label}</span>{/if}
        </button></li>
        {#each PHONE_MORE_ITEMS as item (item.id)}
          <li><a class="row" href={`#/${item.id}`} class:active={item.id === current}
            aria-current={item.id === current ? "page" : undefined} onclick={close}>
            <Icon name={item.icon} size="md" /><span class="label">{item.label}</span>
          </a></li>
        {/each}
        <li><button type="button" class="row" onclick={() => handOver(onOpenHelp)}>
          <Icon name="help" size="md" /><span class="label">Help</span>
        </button></li>
      </ul>
    {:else}
    <div class="groups">
      {#if recent.length > 0}
        <section aria-labelledby="all-pages-recent">
          <h3 id="all-pages-recent">Recent</h3>
          <ul>
            {#each recent as item (item.id)}
              <li>
                <a href={item.href} onclick={close}>
                  <Icon name={item.icon} size="md" />
                  <span class="label">{item.label}</span>
                </a>
              </li>
            {/each}
          </ul>
        </section>
      {/if}
      {#each groups as group (group.id)}
        <section aria-labelledby={`all-pages-${group.id}`}>
          <h3 id={`all-pages-${group.id}`}>{group.label}</h3>
          {#if group.id === "settings"}
            <!-- REM-POPUP-01 — the one destination the old gear icon promised
                 and the window would not go to. Its sections follow as deep
                 links, which is how an owner finds *a* setting; this is how they
                 open *Settings*. -->
            <a
              class="direct"
              href="#/settings"
              class:active={current === "settings"}
              aria-current={current === "settings" ? "page" : undefined}
              onclick={close}
            >
              <Icon name="settings" size="md" />
              <span class="label">Settings</span>
              <span class="direct-hint">General, security, privacy, account and the rest</span>
            </a>
          {/if}
          <ul>
            {#each group.items as item (item.id)}
              <li>
                <a
                  href={item.href}
                  class:active={item.id === current}
                  aria-current={item.id === current ? "page" : undefined}
                  onclick={close}
                >
                  <Icon name={item.icon} size="md" />
                  <span class="label">{item.label}</span>
                </a>
              </li>
            {/each}
          </ul>
        </section>
      {/each}
    </div>
    {/if}
  </div>
{/if}

<style>
  /* Against the shell, not `fixed`: see Sidebar.svelte on the strip behind a phone's clock. */
  .scrim { position:absolute; inset:0; z-index:var(--z-scrim); border:0; background:var(--overlay); }
  .panel {
    position:fixed; z-index:var(--z-modal); right:var(--space-4); top:calc(var(--topbar-h) + var(--space-2));
    width:min(34rem, calc(100vw - 2 * var(--space-4))); max-height:calc(100dvh - var(--topbar-h) - 2 * var(--space-4));
    display:flex; flex-direction:column; gap:var(--space-3);
    padding:var(--space-4); border:1px solid var(--border-strong); border-radius:var(--r-lg);
    background:var(--raised); box-shadow:var(--shadow-2);
  }
  header { display:flex; align-items:center; justify-content:space-between; gap:var(--space-3); }
  .title { display:grid; gap:.1rem; min-width:0; }
  h2 { margin:0; font-size:var(--text-md); }
  .where { margin:0; color:var(--text-3); font-size:var(--text-xs); }
  .where strong { color:var(--text-2); font-weight:600; }
  .find {
    display:flex; align-items:center; gap:.5rem; width:100%; min-height:2.35rem; padding:.4rem .6rem;
    border:1px solid var(--border); border-radius:var(--r-sm); background:var(--sunken);
    color:var(--text-3); font:inherit; font-size:var(--text-sm); text-align:left; cursor:pointer;
  }
  .find:hover { border-color:var(--border-strong); color:var(--text-2); }
  .find span { flex:1 1 auto; min-width:0; }
  .find kbd { font-family:var(--font-mono, monospace); font-size:var(--text-2xs); color:var(--text-3); border:1px solid var(--border); border-radius:var(--r-xs, 4px); padding:0 .3rem; }
  .groups { overflow-y:auto; overscroll-behavior:contain; display:grid; grid-template-columns:minmax(0, 1fr); gap:var(--space-4); }
  h3 { margin:0 0 var(--space-2); color:var(--text-3); font-size:var(--text-2xs); font-weight:700; }
  ul { list-style:none; margin:0; padding:0; display:grid; grid-template-columns:repeat(auto-fill, minmax(min(13rem, 100%), 1fr)); gap:2px; }
  a { display:flex; align-items:center; gap:.6rem; min-height:2.35rem; padding:.42rem .55rem; border-radius:var(--r-sm); color:var(--text-2); font-size:var(--text-sm); text-decoration:none; }
  a:hover { color:var(--text-1); text-decoration:none; }
  @media (hover:hover) { a:hover { background:var(--sunken); } }
  a.active { background:var(--accent-soft); color:var(--accent); font-weight:650; }
  .label { overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
  .direct {
    display:flex; align-items:center; gap:.6rem; min-height:2.6rem; padding:.5rem .6rem; margin-bottom:var(--space-2);
    border:1px solid var(--border); border-radius:var(--r-sm); background:var(--sunken);
    color:var(--text-1); font-size:var(--text-sm); font-weight:600; text-decoration:none;
  }
  .direct:hover { border-color:var(--border-strong); text-decoration:none; }
  .direct.active { border-color:var(--accent); background:var(--accent-soft); color:var(--accent); }
  .direct-hint {
    flex:1 1 auto; min-width:0; overflow:hidden; text-overflow:ellipsis; white-space:nowrap;
    color:var(--text-3); font-size:var(--text-xs); font-weight:400; text-align:right;
  }
  /* On a phone the name needs the room the description takes. */
  @media (max-width: 30rem) { .direct-hint { display:none; } }
  /* A phone: a sheet from the bottom, in reach of a thumb. */
  .rows { display:block; overflow-y:auto; overscroll-behavior:contain; }
  .row {
    width:100%; display:flex; align-items:center; gap:.75rem; min-height:3rem; padding:.4rem .25rem; border:0; border-radius:0;
    background:none; color:var(--text-1); font:inherit; font-size:var(--text-base); text-align:left; cursor:pointer;
  }
  .rows li + li { border-top:1px solid var(--border); }
  .row .state { display:inline-block; margin-left:auto; }
  .row .state::first-letter { text-transform:uppercase; }
  @media (max-width: 40rem) {
    .panel {
      inset:auto 0 0; width:auto; max-height:calc(100dvh - var(--topbar-h));
      border-width:1px 0 0; border-radius:var(--r-lg) var(--r-lg) 0 0;
      padding-bottom:calc(var(--space-4) + env(safe-area-inset-bottom));
    }
    .find { min-height:2.75rem; }
    .close { min-width:2.75rem; min-height:2.75rem; }
  }
  /* A touch screen has no keys to press. */
  @media (pointer: coarse) { .find kbd { display:none; } }
</style>
