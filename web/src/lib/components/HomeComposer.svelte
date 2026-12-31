<script lang="ts">
  /**
   * QUI-H01 — Home opens with a composer, so landing on Home feels like
   * landing in Chat. It is the same frame, the same controls in the same order
   * and the same send button as Chat, Build, Design and Tasks.
   *
   * It does not send anything itself. The message is handed to Chat
   * (`chatHandoff.ts`), which starts a new conversation and sends it through
   * the one governed send path; Home then opens Chat to show it. The model,
   * mode and project chosen here go with it.
   *
   * QUI-H02 — on a first day, with nothing in the workspace yet, the four
   * starters sit under it. A question starter fills the box for the owner to
   * edit; a place starter opens Build or Design.
   */
  import { onMount } from "svelte";
  import { api } from "../api";
  import type { CapabilityGate, ProjectsList } from "../apiTypes";
  import { handOffToChat, takeHomeDraft, homeDraftCount } from "../chatHandoff";
  import { createAttachmentStore } from "../composerAttachments.svelte";
  import { COMPOSER_TOOL_ROUTES, composerMenu } from "../composerCapabilities";
  import type { ConversationProfile } from "../conversationProfile";
  import { inferenceLocation } from "../inferenceLocation";
  import { allProfiles, chatProfiles, modelCatalogues, modelsKnown, refreshModels } from "../models.svelte";
  import { activeComposerProfile } from "../modelReadiness.svelte";
  import { uiPrefs } from "../prefs.svelte";
  import { pickableProjects } from "../projectLifecycle";
  import { readReadiness } from "../readCapabilities.svelte";
  import { isSendKeystroke, sendHint } from "../sendKey";
  import { STARTERS } from "../starters";
  import { forgetSurfaceModel, rememberSurfaceModel, surfaceModel } from "../surfaceModel.svelte";
  import { setWorkProject, workProject } from "../workProject.svelte";
  import Composer from "./Composer.svelte";
  import ComposerActionMenu from "./ComposerActionMenu.svelte";
  import ComposerAttachPanel from "./ComposerAttachPanel.svelte";
  import ComposerChips from "./ComposerChips.svelte";
  import ComposerContext from "./ComposerContext.svelte";
  import DataLocationLine from "./DataLocationLine.svelte";
  import Icon from "./Icon.svelte";
  import ModelPicker from "./ModelPicker.svelte";
  import { canTalk, talkRequest } from "../speech/talk.svelte";
  import ProfileChip from "./ProfileChip.svelte";
  import SendButton from "./SendButton.svelte";
  import VoiceDictationControl from "./VoiceDictationControl.svelte";

  let { showStarters = false }: { showStarters?: boolean } = $props();

  const restoredDraft = takeHomeDraft();
  let text = $state(restoredDraft?.text ?? "");
  let sendNotice = $state<string | null>(null);
  let remainingDrafts = $state(homeDraftCount());
  // QUI-P02 — the new conversation's profile, chosen before it starts.
  let profile = $state<ConversationProfile>(restoredDraft?.profile ?? "standard");
  let input = $state<HTMLTextAreaElement>();
  const attachStore = createAttachmentStore();
  if (restoredDraft !== null) attachStore.set(restoredDraft.attachments);
  let attachOpen = $state(false);
  let projectPickerOpen = $state(false);

  // The model Chat was last set to (or the default) is where this starts; a
  // choice made here goes with the message and becomes Chat's.
  let modelProfile = $state("");
  let model = $state("");
  let modelPicked = $state(false);
  let talkReady = $state(false);
  function talk() {
    talkRequest.ask();
    window.location.hash = "#/new-chat";
  }
  let gates = $state<CapabilityGate[]>([]);
  let projects = $state<ProjectsList | null>(null);

  let selectionStart = $state(0);
  let selectionEnd = $state(0);
  let speechRuntime = $state<"unavailable" | "local" | "cloud">("unavailable");
  let speechCloudLabel = $state("");
  let speechCloudProfile = $state("");
  let voiceActive = $state(false);
  // How the words got here, so the turn's record says "dictated" when they were.
  let dictated = $state(false);
  let typedBefore = false;
  let editedAfter = false;

  onMount(() => {
    void refreshModels();
    void surfaceModel("chat")
      .then((remembered) => {
        if (remembered === null || modelPicked) return;
        modelProfile = remembered.profileId;
        model = remembered.model;
      })
      .catch(() => {});
    void api.capabilityGates().then((view) => (gates = view)).catch(() => {});
    void api.voiceStatus().then((view) => (talkReady = canTalk(view))).catch(() => {});
    void api
      .speechRuntime()
      .then(({ runtime }) => {
        speechRuntime = runtime.effective;
        speechCloudLabel = runtime.cloud_label ?? "";
        speechCloudProfile = runtime.cloud_profile_id ?? "";
      })
      .catch(() => {});
    if (workProject() !== "") void loadProjects();
  });

  async function loadProjects() {
    try {
      projects = await api.projects();
    } catch {
      projects = null;
    }
  }

  const profiles = $derived(chatProfiles());
  const selectedProfile = $derived(profiles.find((entry) => entry.selected) ?? null);
  const activeProfile = $derived(activeComposerProfile(profiles, modelProfile, model, allProfiles()));
  // QUI-F17 — where the message will go, said here too.
  const dataLocation = $derived(
    activeProfile === null ? null : inferenceLocation(activeProfile, model || activeProfile.model),
  );
  const project = $derived(
    (projects?.projects ?? []).find((entry) => entry.project_id === workProject()) ?? null,
  );
  const contextFacts = $derived([
    ...(project !== null
      ? [
          {
            label: "Project",
            value: `The new chat is filed in ${project.name}. Its instructions and shared files apply.`,
            short: `Filed in ${project.name}`,
            href: `#/projects?project=${encodeURIComponent(project.project_id)}`,
            action: "Open project work",
          },
        ]
      : []),
    ...(attachStore.items.length > 0
      ? [
          {
            label: "Attached",
            value: attachStore.items.map((item) => item.label).join(", "),
            short: `${attachStore.items.length} file${attachStore.items.length === 1 ? "" : "s"}`,
          },
        ]
      : []),
  ]);

  const HANDLED = new Set(["attach-file", "set-project", ...Object.keys(COMPOSER_TOOL_ROUTES)]);
  const readiness = $derived(readReadiness());
  const addItems = $derived(composerMenu("add", "chat", gates, HANDLED, readiness));
  const toolItems = $derived(composerMenu("tools", "chat", gates, HANDLED, readiness));

  function runComposerAction(id: string) {
    if (id === "attach-file") {
      attachOpen = true;
      return;
    }
    if (id === "set-project") {
      projectPickerOpen = !projectPickerOpen;
      if (projectPickerOpen) void loadProjects();
      return;
    }
    const route = COMPOSER_TOOL_ROUTES[id];
    if (route !== undefined) window.location.hash = route;
  }

  function send() {
    if (text.trim() === "" || attachStore.uploading || voiceActive) return;
    const accepted = handOffToChat(text, attachStore.take(), undefined, profile, {
      // What Home shows is what runs, even if it is changed on another device.
      ...(modelPicked || modelProfile !== "" ? { model: { profileId: modelProfile, model } } : {}),
      ...(modelProfile === "" && activeProfile?.model
        ? { shown: { profile_id: activeProfile.profile_id, model: activeProfile.model } }
        : {}),
      ...(dictated ? { voice: { dictated, typedBefore, editedAfter } } : {}),
    });
    if (!accepted) {
      sendNotice = "One new chat is already waiting. Your message is kept here.";
      return;
    }
    sendNotice = null;
    attachStore.clear();
    attachOpen = false;
    text = "";
    dictated = typedBefore = editedAfter = false;
    window.location.hash = "#/new-chat";
  }

  function restoreNextDraft() {
    if (text.trim() !== "" || attachStore.items.length > 0) return;
    const next = takeHomeDraft();
    if (next === null) return;
    text = next.text;
    profile = next.profile ?? "standard";
    attachStore.set(next.attachments);
    remainingDrafts = homeDraftCount();
    sendNotice = null;
  }

  function onKeydown(event: KeyboardEvent) {
    if (!isSendKeystroke(event, uiPrefs.sendKey)) return;
    event.preventDefault();
    send();
  }

  function trackSelection() {
    selectionStart = input?.selectionStart ?? text.length;
    selectionEnd = input?.selectionEnd ?? selectionStart;
  }

  function onVoiceDraft(next: string, cursor: number) {
    text = next;
    selectionStart = selectionEnd = cursor;
    queueMicrotask(() => {
      input?.focus();
      input?.setSelectionRange(cursor, cursor);
    });
  }

  function useStarter(prompt: string) {
    text = prompt;
    input?.focus();
  }
</script>

<Composer
  ariaLabel="New chat composer"
  keepOpen={attachOpen || projectPickerOpen || voiceActive || attachStore.items.length > 0 || attachStore.uploading || remainingDrafts > 0 || sendNotice !== null}
  cardClass="home-composer"
  inPage
  inputId="home-prompt"
  inputLabel="Ask Raiker"
  bind:value={text}
  bind:inputEl={input}
  inputProps={{
    placeholder: "Ask Raiker anything…",
    title: sendHint(uiPrefs.sendKey),
    onkeydown: onKeydown,
    oninput: () => { if (dictated) editedAfter = true; trackSelection(); },
    onselect: trackSelection,
    onclick: trackSelection,
    onkeyup: trackSelection,
  }}
  onsubmit={send}
>
  {#snippet above()}
    {#if sendNotice !== null}<p class="note" role="status">{sendNotice}</p>{/if}
    {#if remainingDrafts > 0}<button type="button" class="btn btn-ghost btn-sm restore" disabled={text.trim() !== "" || attachStore.items.length > 0} onclick={restoreNextDraft}>Restore next saved draft ({remainingDrafts})</button>{/if}
    <ComposerChips store={attachStore} />
  {/snippet}

  {#snippet below()}
    {#if attachOpen}
      <ComposerAttachPanel store={attachStore} idPrefix="home" onclose={() => { attachOpen = false; input?.focus(); }} />
    {/if}
    {#if projectPickerOpen}
      <div class="project-choice" role="group" aria-label="Choose a project">
        <label for="home-project-choice">Project for this chat</label>
        <select
          id="home-project-choice"
          class="bar-select"
          value={workProject()}
          onchange={(event) => {
            projectPickerOpen = false;
            setWorkProject((event.currentTarget as HTMLSelectElement).value);
          }}
        >
          <option value="">No project — this chat stands alone</option>
          {#each pickableProjects(projects, workProject()) as entry (entry.project_id)}
            <option value={entry.project_id}>{entry.name}</option>
          {/each}
        </select>
        <button type="button" class="btn btn-ghost btn-sm" onclick={() => (projectPickerOpen = false)}>Done</button>
      </div>
    {/if}
  {/snippet}

  {#snippet left()}
    <ComposerActionMenu kind="add" items={addItems} onchoose={runComposerAction} />
    <ComposerActionMenu kind="tools" items={toolItems} onchoose={runComposerAction} />
    <ComposerContext facts={contextFacts} />
    <ProfileChip bind:profile />
    <ModelPicker
      {profiles}
      catalogues={modelCatalogues()}
      loading={!modelsKnown()}
      {selectedProfile}
      bind:profileId={modelProfile}
      bind:model
      onpicked={() => (modelPicked = true)}
      onchosen={(profileId, chosen) => void rememberSurfaceModel("chat", profileId, chosen)}
      onreset={() => void forgetSurfaceModel("chat")}
    />
  {/snippet}

  {#snippet right()}
    <VoiceDictationControl
      showPrivacy={false}
      draft={text}
      {selectionStart}
      {selectionEnd}
      runtime={speechRuntime}
      cloudLabel={speechCloudLabel}
      cloudProfile={speechCloudProfile}
      onchange={onVoiceDraft}
      ontalk={talkReady ? talk : undefined}
      onfinalized={() => (dictated = true)}
      onactivechange={(active) => {
        voiceActive = active;
        if (active && !dictated) typedBefore = text.trim() !== "";
      }}
    />
    <SendButton disabled={text.trim() === "" || attachStore.uploading || voiceActive} />
  {/snippet}

  {#snippet footer()}
    <DataLocationLine location={dataLocation} attachments={attachStore.items.length} />
  {/snippet}
</Composer>

{#if showStarters}
  <ul class="starters" aria-label="Ways to start">
    {#each STARTERS as starter (starter.id)}
      <li>
        {#if starter.kind === "prompt"}
          <button type="button" class="starter" onclick={() => useStarter(starter.prompt)}>
            <Icon name={starter.icon} size="sm" /><span>{starter.label}</span>
          </button>
        {:else}
          <a class="starter" href={starter.href}>
            <Icon name={starter.icon} size="sm" /><span>{starter.label}</span>
          </a>
        {/if}
      </li>
    {/each}
  </ul>
{/if}

<style>
  .note { margin: 0; font-size: var(--text-xs); color: var(--text-3); }
  .restore { justify-self: start; align-self: flex-start; }
  .project-choice { display: flex; align-items: center; gap: var(--space-2); flex-wrap: wrap; }
  .project-choice label { color: var(--text-2); font-size: var(--text-sm); }
  .project-choice select { min-width: 12rem; }
  .starters {
    list-style: none;
    margin: 0;
    padding: 0;
    display: grid;
    /* Four starters as an even 2 x 2, as Chat and Build show them: never
       three and an orphan, and no label squeezed onto two lines. */
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: var(--space-2);
  }

  .starter {
    display: flex;
    height: 100%;
    align-items: center;
    gap: var(--space-2);
    width: 100%;
    padding: var(--space-2) var(--space-3);
    border: 1px solid transparent;
    border-radius: var(--r-md);
    background: var(--control-fill);
    color: var(--text-1);
    font: inherit;
    font-size: var(--text-sm);
    text-align: left;
    text-decoration: none;
    cursor: pointer;
  }
  .starter :global(svg) { flex: none; }
  .starter:hover { background: var(--control-fill-hover); }
</style>
