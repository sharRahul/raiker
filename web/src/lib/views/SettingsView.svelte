<script lang="ts">
  import { keepInView } from "../keepInView";
  import { failure } from "../errorCopy";
  import { onMount, tick } from "svelte";
  import { applyAccent, loadAccent, saveAccent, type Accent } from "../accent";
  import { applyIconChoice, loadIconChoice, saveIconChoice, type IconChoice } from "../theme";
  import { applyTheme, loadThemeChoice, saveThemeChoice, type ThemeChoice } from "../theme";
  import PageState from "../components/PageState.svelte";
  import { api, ApiError } from "../api";
  import { applyAppearance, applyUiPrefs } from "../prefs.svelte";
  import { announceDeliveryChanged } from "../deliveryPolicy.svelte";
  import { guardUnload, registerLeaveGuard } from "../leaveGuard";
  import { askConfirm } from "../confirm.svelte";
  import General from "./settings/General.svelte";
  import Notification from "./settings/Notification.svelte";
  import Personalisation from "./settings/Personalisation.svelte";
  import SecurityLogin from "./settings/SecurityLogin.svelte";
  import Privacy from "./settings/Privacy.svelte";
  import Account from "./settings/Account.svelte";
  import Backups from "./settings/Backups.svelte";
  import Runtime from "./settings/Runtime.svelte";
  import WebAccess from "./settings/WebAccess.svelte";
  import ExecutionProfiles from "./settings/ExecutionProfiles.svelte";
  import Updates from "./settings/Updates.svelte";
  import Voice from "./settings/Voice.svelte";
  import Icon from "../components/Icon.svelte";
  import ModelsView from "./ModelsView.svelte";
  import ProviderUsagePanel from "./models/ProviderUsagePanel.svelte";
  import ModelPricingPanel from "../components/ModelPricingPanel.svelte";
  import {
    ADVANCED_SETTINGS,
    SECTION_ALIASES,
    COMPUTER_SECTIONS_NOTE,
    SETTINGS_SECTIONS as SECTIONS,
    listedSections,
    advancedSettingFromHash,
    type AdvancedSetting,
  } from "../settingsSections";
  import { isPhone, onAnotherDevice } from "../phone.svelte";

  const elsewhere = onAnotherDevice();
  const LISTED = listedSections(elsewhere);
  /** Group names in rail order, taken from the sections themselves (the Settings grouping). */
  const GROUPS = [...new Set(LISTED.map((section) => section.group))];

  let { principal = "—", tab = "general" }: { principal?: string; tab?: string } = $props();


  let active = $derived.by<string>(() => {
    const wanted = SECTION_ALIASES[tab] ?? tab;
    return SECTIONS.some((section) => section.id === wanted) ? wanted : "general";
  });
  /** The open segment of Settings › Advanced, from the address. */
  let advancedKind = $state<AdvancedSetting>(
    typeof window === "undefined" ? "runtime" : advancedSettingFromHash(window.location.hash),
  );
  $effect(() => {
    const read = () => {
      advancedKind = advancedSettingFromHash(window.location.hash);
      atList = namesNoSection();
    };
    window.addEventListener("hashchange", read);
    return () => window.removeEventListener("hashchange", read);
  });
  /**
   * A phone has no room for the rail beside a section, and as a strip it ran
   * off the side. There Settings is a list, and each section a page with a way
   * back: `#/settings` is the list, an address naming a section is the section.
   */
  const phone = $derived(isPhone());
  const namesNoSection = () => typeof window !== "undefined" && /^#\/settings\/?(?:\?(?!.*\b(?:tab|section)=).*)?$/.test(window.location.hash);
  let atList = $state(namesNoSection());
  const listing = $derived(phone && atList);
  let layoutElement = $state<HTMLElement>();
  function backToList() {
    const left = active;
    atList = true;
    openThenFocus("#/settings", `[data-section="${left}"]`);
  }
  /**
   * A new address moves focus to the page (`App.svelte`), a moment after it is
   * set. Placing focus before that lost it again now and then, so it waits.
   */
  function openThenFocus(hash: string, selector: string) {
    const place = () => void tick().then(() => layoutElement?.querySelector<HTMLElement>(selector)?.focus());
    if (window.location.hash === hash) return place();
    window.addEventListener("hashchange", () => setTimeout(place, 0), { once: true });
    window.location.hash = hash;
  }

  function selectAdvanced(next: AdvancedSetting) {
    advancedKind = next;
    window.location.hash = `#/settings?tab=advanced&kind=${next}`;
  }
  let settings = $state<Record<string, unknown>>({});
  let status = $state<{ vault: string; mfa_enrolled: boolean; username: string }>({
    vault: "missing",
    mfa_enrolled: false,
    username: "—",
  });
  let loadError = $state<string | null>(null);

  // One serialized save queue. Each write is optimistic in the UI, confirmed
  // by the server, and rolled back to the last server snapshot on failure so
  // a failed write is never silently kept.
  let serverSettings: Record<string, unknown> = {};
  let saveState = $state<"idle" | "saving" | "saved" | "error">("idle");
  let saveDetail = $state<string | null>(null);
  let dirty = $state(false);
  let dirtySections = $state<string[]>([]);
  /*
   * Which section each unsaved key was edited in.
   *
   * A save acknowledges *the revision it submitted*, so the marks are
   * recomputed from the keys still outstanding, which needs to know where each
   * key lives.
   */
  let keySection: Record<string, string> = {};

  /*
   * Appearance is a reversible preview.
   *
   * Density and typeface follow the draft as it changes, so the owner sees a
   * choice before keeping it; Discard, or leaving with the edit unsaved, puts
   * the confirmed appearance back. Theme is kept on this device rather than on
   * the account, and joins the same Save and Discard: chosen, it previews;
   * saved, it is remembered here.
   */
  const initialTheme = loadThemeChoice();
  let confirmedTheme = $state<ThemeChoice>(initialTheme);
  let themeDraft = $state<ThemeChoice>(initialTheme);
  const initialAccent = loadAccent();
  let confirmedAccent = $state<Accent>(initialAccent);
  let accentDraft = $state<Accent>(initialAccent);
  const initialIcon = loadIconChoice();
  let confirmedIcon = $state<IconChoice>(initialIcon);
  let iconDraft = $state<IconChoice>(initialIcon);
  const themeDirty = $derived(themeDraft !== confirmedTheme || accentDraft !== confirmedAccent || iconDraft !== confirmedIcon);

  function chooseIcon(value: IconChoice) {
    iconDraft = value;
    applyIconChoice(value);
    saveState = "idle";
  }
  /** Anything this page would lose by leaving: a server key or the theme. */
  const unsaved = $derived(dirty || themeDirty);
  const markedSections = $derived(
    themeDirty && !dirtySections.includes("personalisation")
      ? [...dirtySections, "personalisation"]
      : dirtySections,
  );

  function chooseTheme(value: ThemeChoice) {
    themeDraft = value;
    applyTheme(value);
    saveState = "idle";
  }

  function chooseAccent(value: Accent) {
    accentDraft = value;
    applyAccent(value);
    saveState = "idle";
  }

  /** Set once the settings have been read; until then there is no draft to preview. */
  let loaded = $state(false);
  $effect(() => {
    if (loaded) applyAppearance(settings);
  });

  async function load() {
    loadError = null;
    try {
      const s = await api.settings();
      // An edit made while this read was in flight must survive it.
      // The controls render before the read resolves, so a fast owner (or a
      // second load triggered by a re-mount) could choose a value, watch the
      // control show it, and then have the arriving snapshot overwrite it
      // underneath — leaving the page dirty with the *old* value and saving
      // that on the next Save. Server values are the base; unsaved edits are
      // reapplied on top, and `serverSettings` still records what the server
      // actually holds so Discard and the failure rollback stay honest.
      const unsaved = dirty ? changedFromServer() : {};
      settings = { ...s.settings, ...unsaved };
      serverSettings = { ...s.settings };
      revision = s.revision;
      status = s.status;
      loaded = true;
      // The value chosen early may be the one already stored, which is nothing
      // to save: left marked, no Save could clear it and the page held the owner.
      recomputeDirty();
    } catch (e) {
      loadError = failure("Settings could not be read", "No setting was changed.", "Reload the page.", e);
    }
  }

  /** The keys the owner has changed since the last confirmed server snapshot. */
  function changedFromServer(): Record<string, unknown> {
    const changed: Record<string, unknown> = {};
    for (const [key, value] of Object.entries(settings)) {
      if (JSON.stringify(serverSettings[key]) !== JSON.stringify(value)) changed[key] = value;
    }
    return changed;
  }

  /** Refusals the server words by code, so the page can say which value it could not use. */
  const SAVE_REFUSALS: Record<string, string> = {
    invalid_quiet_hours_time: "Quiet hours need a start and an end written as a time of day.",
    quiet_hours_empty: "Quiet hours cannot start and end at the same time.",
    invalid_quiet_hours_timezone: "Quiet hours name a time zone Raiker does not recognise.",
    invalid_quiet_hours_switch: "A quiet-hours switch was not on or off.",
    invalid_interrupt_switch: "An interrupt switch was not on or off.",
    invalid_personalisation_value: "That density or typeface is not one Raiker offers, so the appearance you had is kept.",
  };

  function save(patch: Record<string, unknown>) {
    settings = { ...settings, ...patch };
    for (const key of Object.keys(patch)) keySection[key] = active;
    // Choosing the value already stored is not a change. Marking it one put up
    // "You have unsaved changes" beside "All changes saved", and the leave guard
    // then held the owner on a page with nothing to save.
    recomputeDirty();
    if (dirty) saveState = "idle";
  }

  /** Restate what is still unsaved, from the keys rather than from a flag. */
  function recomputeDirty() {
    const outstanding = Object.keys(changedFromServer());
    dirty = outstanding.length > 0;
    dirtySections = [
      ...new Set(
        outstanding
          .map((key) => keySection[key])
          .filter((section): section is string => section !== undefined),
      ),
    ];
  }

  /*
   * A save acknowledges the revision it submitted, and only that.
   *
   * `push` snapshotted the settings, awaited the request, and then cleared the
   * dirty state outright. Everything about that is fine until the owner edits
   * something while the request is in flight — and nothing stopped them, because
   * the inputs and both buttons stayed live. Then:
   *
   *   * the green "All changes saved" covered an edit that was never sent, so
   *     the owner left the page believing a setting was stored that was not;
   *   * a second Save could overtake the first, and whichever answered last
   *     wrote its own snapshot into `serverSettings`;
   *   * a *failed* save replaced the whole draft with the older server snapshot,
   *     discarding the newer edit along with the rejected one.
   *
   * Two rules fix all three. Only one save is in flight at a time — the guard is
   * in the function, not only on the button, because a disabled button is a
   * presentation. And what the page claims afterwards is recomputed from the
   * keys that still differ from what the server confirmed, so an edit made
   * during the request stays unsaved, stays marked, and is what the next Save
   * sends. On failure only the keys this request carried are rolled back.
   */
  /**
   * 13.2 #6 — the revision the page read. A save sends it with what each key it
   * changed held then; the server merges a stale save whose keys nobody else
   * touched, and refuses one that would overwrite a newer value of the same key.
   */
  let revision: string | null = null;
  let conflict = $state(false);
  /**
   * What the save in flight is sending, or `null`. Leaving while it is out
   * loses nothing the request does not carry: the request finishes on its own
   * (TO_BE_FIXED, *Settings may hold a navigation made the instant a save
   * returns* — the page asked "Leave without saving?" between the server's
   * answer and the page reading it, and a declined prompt kept it on Settings).
   */
  let inFlight: Record<string, unknown> | null = null;

  /** Every unsaved server key is already in the request that is out, and the theme is saved. */
  function coveredBySave(): boolean {
    if (inFlight === null || themeDirty) return false;
    const sent = inFlight;
    const keys = new Set([...Object.keys(settings), ...Object.keys(sent)]);
    return [...keys].every((key) => JSON.stringify(settings[key]) === JSON.stringify(sent[key]));
  }

  async function push() {
    if (saveState === "saving") return;
    const snapshot = { ...settings };
    const changed = changedFromServer();
    if (Object.keys(changed).length === 0 && Object.keys(serverSettings).every((key) => key in snapshot)) {
      // Only the theme changed: it is this device's, so nothing goes to the server.
      saveThemeChoice(themeDraft);
      confirmedTheme = themeDraft;
      saveAccent(accentDraft);
      confirmedAccent = accentDraft;
      saveIconChoice(iconDraft);
      confirmedIcon = iconDraft;
      saveState = "saved";
      saveDetail = null;
      return;
    }
    const base: Record<string, unknown> = {};
    for (const key of Object.keys(changed)) base[key] = serverSettings[key] ?? null;
    // A key removed by this edit is a change too.
    for (const key of Object.keys(serverSettings)) if (!(key in snapshot)) base[key] = serverSettings[key];
    saveState = "saving";
    conflict = false;
    inFlight = snapshot;
    try {
      const answer = await api.putSettings(snapshot, revision, base);
      // The rule: an answer without the document is read as "what was sent".
      const saved = {
        settings: answer && typeof answer.settings === "object" && answer.settings !== null ? answer.settings : snapshot,
        revision: typeof answer?.revision === "string" ? answer.revision : null,
        merged_keys: Array.isArray(answer?.merged_keys) ? answer.merged_keys : [],
      };
      revision = saved.revision;
      // The server's document, which may hold another surface's newer keys.
      const madeDuringSave: Record<string, unknown> = {};
      for (const [key, value] of Object.entries(settings)) {
        if (JSON.stringify(snapshot[key]) !== JSON.stringify(value)) madeDuringSave[key] = value;
      }
      serverSettings = { ...saved.settings };
      settings = { ...saved.settings, ...madeDuringSave };
      saveDetail =
        saved.merged_keys.length > 0
          ? `Saved. ${saved.merged_keys.length === 1 ? "One setting" : `${saved.merged_keys.length} settings`} changed elsewhere since this page opened ${saved.merged_keys.length === 1 ? "was" : "were"} kept as ${saved.merged_keys.length === 1 ? "it was" : "they were"}.`
          : null;
      applyUiPrefs(saved.settings);
      // The draft may still hold edits made during the save; keep previewing it.
      applyAppearance(settings);
      if (themeDirty) {
        saveThemeChoice(themeDraft);
        confirmedTheme = themeDraft;
        saveAccent(accentDraft);
        confirmedAccent = accentDraft;
        saveIconChoice(iconDraft);
        confirmedIcon = iconDraft;
      }
      // Quiet hours are evaluated on the server; tell the dock and
      // the approval card to re-read them now rather than at their next tick.
      announceDeliveryChanged();
      recomputeDirty();
      // "All changes saved" is a claim about now, not about the request. If the
      // owner changed something while it was out, the page is dirty again and
      // says so rather than reporting a state it has already left.
      saveState = dirty ? "idle" : "saved";
    } catch (e) {
      if (e instanceof ApiError && e.reasonCode === "settings_conflict") {
        // Nothing was written, and nothing is rolled back: the edit is still
        // the owner's. They choose whether to see the newer values first.
        conflict = true;
        saveState = "error";
        saveDetail =
          "Not saved: a setting you changed here was also changed somewhere else — another tab or page — since this page opened. Your edits are still here.";
        return;
      }
      // Roll back what was rejected. An edit made while the request was out is
      // newer than the server's copy and was never part of the refusal.
      const madeDuringSave: Record<string, unknown> = {};
      for (const [key, value] of Object.entries(settings)) {
        if (JSON.stringify(snapshot[key]) !== JSON.stringify(value)) madeDuringSave[key] = value;
      }
      settings = { ...serverSettings, ...madeDuringSave };
      recomputeDirty();
      saveState = "error";
      const kept = Object.keys(madeDuringSave).length > 0;
      const worded = e instanceof ApiError && e.reasonCode ? SAVE_REFUSALS[e.reasonCode] : undefined;
      saveDetail =
        (worded ?? failure("Settings were not saved", "Your saved settings are as they were.", "Try again.", e)) +
        (kept
          ? " The rejected changes were rolled back; what you changed while it was saving is still unsaved."
          : " Your change was rolled back.");
    } finally {
      inFlight = null;
    }
  }

  /** After a conflict: read the newer settings, keeping none of this page's edits. */
  async function showNewer() {
    conflict = false;
    dirty = false;
    keySection = {};
    dirtySections = [];
    saveState = "idle";
    saveDetail = null;
    await load();
  }

  function discard() {
    settings = { ...serverSettings };
    themeDraft = confirmedTheme;
    applyTheme(confirmedTheme);
    iconDraft = confirmedIcon;
    accentDraft = confirmedAccent;
    applyAccent(confirmedAccent);
    applyIconChoice(confirmedIcon);
    keySection = {};
    dirty = false;
    dirtySections = [];
    saveState = "idle";
    saveDetail = null;
  }

  function selectSection(id: string) {
    active = id;
    const hash = `#/settings?tab=${encodeURIComponent(id)}`;
    if (!phone) {
      window.location.hash = hash;
      return;
    }
    atList = false;
    openThenFocus(hash, ".back");
  }

  /**
   * Leaving Settings with edits that were never saved asks
   * first. Moving between sections keeps the draft (this page stays mounted),
   * so only a route away from Settings is a question; a reload or a closed tab
   * gets the browser's own prompt.
   */
  const UNSAVED_QUESTION = {
    title: "Leave Settings without saving?",
    body: "You have changes in Settings that are not saved. Leaving discards them.",
    confirmLabel: "Leave without saving",
    danger: true,
  } as const;

  function leavingSettings(nextHash: string): boolean {
    return !/^#\/settings(?:[?/]|$)/.test(nextHash);
  }

  onMount(() => {
    void load();
    const unguard = registerLeaveGuard((nextHash) => {
      if (!unsaved || !leavingSettings(nextHash) || coveredBySave()) return true;
      // Asked in Raiker's own dialog; the shell waits on the answer.
      return askConfirm({ ...UNSAVED_QUESTION });
    });
    // A closed tab can cancel the request, so the browser still asks then.
    const unguardUnload = guardUnload(() => unsaved);
    return () => {
      unguard();
      unguardUnload();
      // Left with a previewed appearance unsaved: the rest of Raiker shows
      // what is actually kept, not what was being tried.
      applyAppearance(serverSettings);
      applyTheme(confirmedTheme);
      applyAccent(confirmedAccent);
      applyIconChoice(confirmedIcon);
    };
  });
</script>

<!-- The topbar already says "Settings" and lists what is here. Repeating both
     as a heading and a sentence made this the one page that named itself twice
     before showing anything — Models, Tasks and Extensions all open with a
     single guide link instead, and this now matches them. The heading stays for
     the landmark; the sentence's job belongs to the guide. -->
<!-- The help panel behind ? opens on this page's article, so the
     page no longer spends a line on its own guide link. -->
<h2 class="sr-only">Settings</h2>

{#if loadError}
  <PageState state="error" title="Couldn't load settings" detail={loadError} />
{/if}

<div class="save-status" aria-live="polite">
  {#if saveState === "saving"}
    <p class="notice" role="status">Saving…</p>
  {:else if saveState === "saved"}
    <p class="notice notice-ok" role="status">All changes saved.{saveDetail ? ` ${saveDetail.replace(/^Saved\. /, "")}` : ""}</p>
  {:else if saveState === "error"}
    <p class="notice notice-danger" role="alert">{saveDetail}</p>
    {#if conflict}
      <button type="button" class="btn btn-ghost btn-sm" onclick={showNewer}>Show the newer settings (drops these edits)</button>
    {/if}
  {/if}
</div>

<div class="settings-layout" class:listing bind:this={layoutElement}>
  {#if !phone || listing}
  <nav class="section-rail" aria-label="Settings sections" use:keepInView={active}>
    <!-- The group order is derived from the one list rather than
         restated here, so a new section joins its group without touching this
         file. Hard-coding the names is exactly the two-lists-that-can-disagree
         shape the section list's own comment warns about. -->
    {#each GROUPS as group (group)}
      <div class="rail-section" role="group" aria-label={`${group} settings`}>
        <p class="rail-group">{group}</p>
        {#each LISTED.filter((section) => section.group === group) as section (section.id)}
          <button
            type="button"
            class="rail-item"
            class:active={!listing && active === section.id}
            aria-current={!listing && active === section.id ? "page" : undefined}
            data-section={section.id}
            onclick={() => selectSection(section.id)}
          >
            <Icon name={section.icon} size="md" /><span>{section.label}</span>{#if markedSections.includes(section.id)}<span class="dirty-dot" aria-label="Unsaved changes"></span>{/if}{#if listing}<Icon name="chevron-right" size="sm" />{/if}
          </button>
        {/each}
      </div>
    {/each}
    {#if elsewhere}<p class="computer-note"><Icon name="host" size="sm" /><span>{COMPUTER_SECTIONS_NOTE}</span></p>{/if}
  </nav>
  {:else}
    <button type="button" class="btn btn-ghost back" onclick={backToList}><Icon name="chevron-left" size="sm" /> All settings</button>
  {/if}

  <div class="section-body">
    {#if listing}
      <!-- The list is the page; a section opens in its place. -->
    {:else if active === "general"}
      <General {settings} {save} />
    {:else if active === "account"}
      <Account {settings} {save} {status} />
    {:else if active === "backups"}
      <Backups />
    {:else if active === "notification"}
      <Notification {settings} {save} />
    {:else if active === "personalisation"}
      <Personalisation {settings} {save} theme={themeDraft} {chooseTheme} accent={accentDraft} {chooseAccent} iconChoice={iconDraft} {chooseIcon} />
    {:else if active === "security"}
      <SecurityLogin />
    {:else if active === "privacy"}
      <Privacy {settings} {save} />
    {:else if active === "execution-profiles"}
      <ExecutionProfiles />
    {:else if active === "web-access"}
      <WebAccess />
    {:else if active === "voice"}
      <Voice />
    {:else if active === "updates"}
      <Updates />
    {:else if active === "advanced"}
      <!-- The developer and runtime settings, one segment at a time.
           Every other section opens with its own name; this one
           opened on its segment control and a sub-heading. -->
      <header class="page-heading"><h2>Advanced</h2></header>
      <div class="segmented advanced-segments" role="group" aria-label="Advanced settings">
        {#each ADVANCED_SETTINGS as item (item.id)}
          <button
            type="button"
            class="segment"
            aria-pressed={advancedKind === item.id}
            onclick={() => selectAdvanced(item.id)}>{item.label}</button
          >
        {/each}
      </div>
      {#if advancedKind === "runtime"}
        <Runtime {principal} {settings} {save} />
      {:else if advancedKind === "models"}
        <ModelsView view="routing" />
      {:else}
        <ProviderUsagePanel />
        <ModelPricingPanel />
      {/if}
    {/if}
    {#if unsaved}
      <div class="save-bar" role="region" aria-label="Unsaved settings changes" data-dock-clear>
        <strong>You have unsaved changes</strong>
        <div><button class="btn btn-ghost" type="button" onclick={discard} disabled={saveState === "saving"}>Discard changes</button><button class="btn btn-primary" type="button" onclick={push} disabled={saveState === "saving"}>{saveState === "saving" ? "Saving…" : "Save changes"}</button></div>
      </div>
    {/if}
  </div>
</div>

<style>
  .save-status {
    min-height: 0;
    margin-bottom: var(--space-3);
  }
  .save-status .notice {
    margin: 0;
  }
  .settings-layout {
    display: grid;
    grid-template-columns: minmax(12rem, 14rem) minmax(0, 1fr);
    gap: var(--space-6);
    align-items: start;
  }
  .section-rail {
    display: flex;
    flex-direction: column;
    gap: 2px;
    position: sticky;
    /* The page's own padding already clears the top bar; counting the bar
       again moved the rail 60 px between short and long pages. */
    top: 0;
  }
  .rail-section { display: grid; gap: 2px; }
  .rail-section + .rail-section { margin-top: var(--space-4); }
  .rail-item {
    text-align: left;
    display: grid; grid-template-columns: auto 1fr auto; align-items: center; gap: .55rem;
    min-height: 44px; padding: var(--space-2) var(--space-3);
    border: none;
    border-radius: var(--r-sm);
    background: none;
    color: var(--text-1);
    font: inherit;
    cursor: pointer;
  }
  /* Touch leaves a hover behind on whatever lands under the finger. */
  @media (hover: hover) {
    .rail-item:hover {
      background: var(--sunken);
    }
  }
  .rail-item.active {
    background: var(--accent-soft);
    color: var(--accent);
    font-weight: 500;
  }
  .section-body {
    min-width: 0;
  }
  .advanced-segments {
    margin-bottom: var(--space-4);
  }
  .page-heading { margin-bottom: var(--space-3); }
  .page-heading h2 { margin: 0; }
  /* A navigation group label, which the finding names as a place
     for sentence case. Caps at 2xs with .09em tracking was four typographic
     devices doing the job of one. */
  .rail-group { margin: var(--space-2) var(--space-3); color: var(--text-3); font-size: var(--text-xs); font-weight: 500; }
  .dirty-dot { width: .45rem; height: .45rem; border-radius: 50%; background: var(--warning); }
  .save-bar { position: sticky; bottom: var(--space-3); z-index: var(--z-raised); width: 100%; margin-top: var(--space-5); padding: var(--space-3) var(--space-4); display: flex; align-items: center; justify-content: space-between; gap: var(--space-3); border: 1px solid var(--accent-border); border-radius: var(--r-lg); background: var(--surface); box-shadow: var(--shadow-2); }
  .save-bar div { display: flex; gap: var(--space-2); }
  /* At 200% zoom the rail and a card no longer fit side by side: the rail
     becomes wrapping rows above the page, and the card gets the whole width. */
  @media (max-width: 960px) {
    .settings-layout { grid-template-columns: minmax(0, 1fr); gap: var(--space-4); }
    .section-rail { position: static; gap: var(--space-2); }
    /* The label keeps its own column, so a second row of links starts under
       the first one and not under the label. */
    .rail-section { display: flex; flex-wrap: wrap; align-items: center; padding-left: 7.5rem; }
    .rail-section + .rail-section { margin-top: 0; }
    .rail-group { width: 7.5rem; margin: 0 0 0 -7.5rem; }
  }
  .computer-note { display: flex; gap: var(--space-2); margin: var(--space-3) 0 0; padding: 0 var(--space-3); color: var(--text-2); font-size: var(--text-sm); }
  .computer-note :global(svg) { flex: none; margin-top: .15rem; }
  .back { justify-self: start; min-height: 2.75rem; margin-left: calc(-1 * var(--space-3)); }
  /* A narrow window or a phone on its side: one row to swipe. */
  @media (min-width: 40.01rem) and (max-width: 47.9rem) {
    .section-rail { flex-direction: row; overflow-x: auto; scrollbar-width: none; margin: 0 calc(-1 * var(--space-2)); }
    .rail-section { flex-wrap: nowrap; flex: none; padding-left: 0; }
    .rail-group { display: none; }
    .rail-item { white-space: nowrap; }
    .computer-note { flex: 0 0 18rem; margin: 0; }
  }
  /* A phone held upright: the list is the page. */
  @media (max-width: 40rem) {
    .settings-layout { gap: var(--space-2); }
    .section-rail { gap: var(--space-4); }
    .rail-section { display: grid; gap: 0; padding-left: 0; border: 1px solid var(--border); border-radius: var(--r-md); background: var(--raised); overflow: hidden; }
    .rail-group { width: auto; margin: 0; padding: var(--space-3) var(--space-3) var(--space-1); }
    .rail-item { grid-template-columns: auto 1fr auto auto; min-height: 3rem; border-radius: 0; }
    .rail-item + .rail-item { border-top: 1px solid var(--border); }
  }
</style>
