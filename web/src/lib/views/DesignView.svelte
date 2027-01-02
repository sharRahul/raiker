<script lang="ts">
  import TurnSpeed from "../components/TurnSpeed.svelte";
  import { duration } from "../turnReceipt";
  import { dropKeyboard } from "../keyboardRoom";
  import { failure as recoveryFailure } from "../errorCopy";
  import { isSendKeystroke, sendHint } from "../sendKey";
  import { uiPrefs } from "../prefs.svelte";
  import { askConfirm } from "../confirm.svelte";
  import { carryWorkDraft, workDraft } from "../workDraft.svelte";
  import { pickableProjects } from "../projectLifecycle";
  /**
   * Design — describe an image, and it answers with one.
   *
   * This was a form over a gallery: a textarea, two selects, a Generate button,
   * and a grid of results underneath. That shape is wrong for what the page
   * actually is. Asking a model for an image is the same act as asking it for
   * prose or for a patch — you say something, it answers, you look at the answer
   * and say the next thing — so it belongs beside Chat and Build in the
   * navigation and it uses their composer, not a second kind of input.
   *
   * The transcript reads oldest to newest, and a refusal is a turn in it rather
   * than an absence. Generating an image is a hosted model call, so it can be
   * refused by the capability gate, by a provider that is not connected, or by
   * a missing credential — three states with three different remedies. The runtime
   * records every attempt, so the answer to "I pressed Generate and got nothing"
   * is in the thread, at the point it happened, and not in the audit log.
   */
  import { onMount, tick } from "svelte";
  import Composer from "../components/Composer.svelte";
  import DesignStarters, { type Starter } from "../components/DesignStarters.svelte";
  import ComposerActionMenu from "../components/ComposerActionMenu.svelte";
  import { readImageRequest, sizeForShape } from "../imageRequest";
  import ModelPicker from "../components/ModelPicker.svelte";
  import SetupStrip from "../components/SetupStrip.svelte";
  import ComposerContext from "../components/ComposerContext.svelte";
  import DataLocationLine from "../components/DataLocationLine.svelte";
  import SendButton from "../components/SendButton.svelte";
  import { inferenceLocation } from "../inferenceLocation";
  import VoiceDictationControl from "../components/VoiceDictationControl.svelte";
  import Icon from "../components/Icon.svelte";
  import DesignCanvasRegion from "../components/DesignCanvasRegion.svelte";
  import DesignDocuments from "../components/DesignDocuments.svelte";
  import TabStrip from "../components/TabStrip.svelte";
  // The research turn already records every page it read; these are
  // what make those records openable here rather than only in the conversation.
  import Markdown from "../components/Markdown.svelte";
  import SourceChips from "../components/SourceChips.svelte";
  import SourceExcerptPanel from "../components/SourceExcerptPanel.svelte";
  import { citedSourceIds, sentenceAround, sourcesForTurn } from "../citations";
  import {
    MAX_REFERENCES,
    referenceFromResearch,
    referencesToSend,
    type DesignReference,
  } from "../designReferences";
  import { designPrimaryAction, MAX_DESIGN_VARIATIONS } from "../designAssets";
  import { routeStateFromHash } from "../routeState";
  import { densityGap, workSurface } from "../workSurface";
  import { api, ApiError, streamPrompt } from "../api";
  import TurnStatusLine from "../components/TurnStatusLine.svelte";
  import { collectText } from "../turnPhases";
  import type { AgentResponse, StreamEvent } from "../apiTypes";
  import { alreadyResumedElsewhere, watchForResumableTurns, type ResumeWatcher } from "../approvalResume";
  import { contract } from "../generated/apiContract";
  import { providerName } from "../format";
  import { runtimeBlock } from "../capabilityModel";
  import { composerMenu } from "../composerCapabilities";
  import { readReadiness, refreshReadCapabilities } from "../readCapabilities.svelte";
  import { setWorkProject, workProject } from "../workProject.svelte";
  import { imageCandidates, modelName } from "../modelPresentation";
  import { isReachableProfile } from "../modelReadiness.svelte";
  import { forgetSurfaceModel, rememberSurfaceModel, surfaceModel } from "../surfaceModel.svelte";
  import type {
    CapabilityGate,
    ImageGenerationsView,
    ModelsView,
    ProjectsList,
    TurnSourceExcerptView,
    TurnSourceView,
  } from "../apiTypes";


  /** What this mode is about, and how tightly it packs it. */
  const surface = workSurface("design");

  let {
    /** The owner's projects, so the composer can name the one work runs in. */
    projects = null,
  }: { projects?: ProjectsList | null } = $props();

  /*
   * Two layers, one surface. **Images** is the Asset layer this view
   * has always been; **Documents** is the structured canvas beside it. The
   * link `#/design?view=documents` opens on the second.
   */
  const layerInLink = () => (window.location.hash.includes("view=documents") ? "documents" : "images");
  let mode = $state<"images" | "documents">(layerInLink());
  // The same link followed while Design is already open.
  onMount(() => {
    const follow = () => {
      if (!/^#\/design(\?|$)/.test(window.location.hash) || mode === layerInLink()) return;
      mode = layerInLink();
      if (mode === "images") void load();
    };
    window.addEventListener("hashchange", follow);
    return () => window.removeEventListener("hashchange", follow);
  });

  let view = $state<ImageGenerationsView | null>(null);
  let modelsError = $state<string | null>(null);
  let loadError = $state<string | null>(null);
  let gates = $state<CapabilityGate[]>([]);
  /** Until the permissions are read, nothing may be said to be turned off. */
  let gatesRead = $state<"reading" | "read" | "failed">("reading");
  let models = $state<ModelsView | null>(null);
  let busy = $state(false);
  /** How many pictures the request being drawn asked for. */
  let making = $state(1);
  /** How long the last picture took; images have no tokens to count. */
  let madeIn = $state<number | null>(null);
  /** What is being made, shown on the placeholder while the provider works. */
  let generatingPrompt = $state("");
  const generatingAspect = $derived.by(() => {
    const match = /^(\d+)x(\d+)$/.exec(String(size ?? ""));
    return match ? `${match[1]} / ${match[2]}` : "1 / 1";
  });
  let failure = $state<string | null>(null);
  let threadEl = $state<HTMLDivElement | undefined>();
  let promptEl = $state<HTMLTextAreaElement | undefined>();
  let starterNotice = $state("");
  let starterNeedsImage = $state(false);
  let importing = $state(false);
  let templatesOpen = $state(false);
  let promptSelectionStart = $state(0);
  let promptSelectionEnd = $state(0);
  let speechRuntime = $state<"unavailable" | "local" | "cloud">("unavailable");
  let speechCloudLabel = $state("");
  let speechCloudProfile = $state("");
  let voiceActive = $state(false);

  function trackPromptSelection() {
    promptSelectionStart = promptEl?.selectionStart ?? draft.text.length;
    promptSelectionEnd = promptEl?.selectionEnd ?? promptSelectionStart;
  }

  function onVoiceDraft(next: string, cursor: number) {
    draft.text = next;
    promptSelectionStart = cursor;
    promptSelectionEnd = cursor;
    queueMicrotask(() => {
      promptEl?.focus();
      promptEl?.setSelectionRange(cursor, cursor);
    });
  }

  async function importImage(event: Event) {
    const input = event.currentTarget as HTMLInputElement;
    const file = input.files?.[0];
    input.value = "";
    if (!file || importing) return;
    importing = true;
    failure = null;
    try {
      const data = await new Promise<string>((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(String(reader.result).split(",", 2)[1] ?? "");
        reader.onerror = () => reject(reader.error);
        reader.readAsDataURL(file);
      });
      const result = await contract.importDesignAsset({ filename: file.name, media_type: file.type, data_base64: data, project_id: project?.project_id ?? null });
      await load();
      selectedId = result.generation.generation_id;
      starterNotice = "";
      starterNeedsImage = false;
    } catch (error) {
      failure = recoveryFailure("Importing the image was not confirmed", "The image may already be in history.", "Check the image history before importing the file again.", error);
    } finally { importing = false; }
  }

  async function chooseStarter(starter: Starter) {
    if (draft.text.trim() && !(await askConfirm({
      title: "Replace your draft?",
      body: "Choosing this starter will replace the text in your Design draft.",
      confirmLabel: "Replace draft",
    }))) return;
    draft.text = starter.prompt;
    starterNeedsImage = !!starter.needsImage && selectedId === null;
    starterNotice = starterNeedsImage
      ? "Select or import an image before requesting this edit." : "";
    await tick();
    promptEl?.focus();
  }

  const draft = $derived(workDraft(workProject(), "design"));
  /** The size used when the prompt names no shape. */
  let defaultSize = $state("1024x1024");
  /*
   * The object the next instruction is about. Until a request
   * could name a prior generation there was no subject to select.
   */
  let selectedId = $state<string | null>(null);
  /** Shape and number are said in the prompt, as anyone would say them; there is
   * no control for either (owner decision, 2026-12-30). An edit makes one
   * picture, and keeps its shape unless the prompt names another. */
  const asked = $derived(readImageRequest(draft.text, MAX_DESIGN_VARIATIONS));
  const size = $derived.by(() => {
    const sizes = view?.sizes ?? [];
    const source = (view?.generations ?? []).find((item) => item.generation_id === selectedId)?.size;
    return sizeForShape(asked.shape, sizes, source !== undefined && sizes.includes(source) ? source : defaultSize);
  });

  /**
   * Design's research layer.
   *
   * The architecture the plan asks for is `Design composer → planning/research
   * agent → global read capabilities → image model`, and the important word in
   * it is the arrow that *is not there*: nothing goes from the read
   * capabilities straight into image generation. A research turn is an ordinary
   * governed turn on the `design` surface with the ordinary catalogue; the
   * picture is made by a separate endpoint that reaches one image provider and
   * has no idea this exists. So "find me references" cannot become "the image
   * model may browse", because the two never share a path.
   *
   * What comes back is the model's own words about pages it read. It is shown
   * as research, above the composer, for the owner to write a prompt from — not
   * spliced into the prompt on their behalf.
   */
  let research = $state<{ question: string; answer: string; turnId: string } | null>(null);
  /** The research turn's events while it streams, and the answer they have written so far. */
  let researchEvents = $state<StreamEvent[]>([]);
  const researchStreamed = $derived(collectText(researchEvents));
  let researching = $state(false);
  let researchError = $state<string | null>(null);
  let retryResearch = $state<{ ask: string; subject: string; projectId: string | null } | null>(null);
  let researchOutcomeUnknown = $state(false);
  let researchSourcesNote = $state<string | null>(null);
  let researchSession = $state<string | null>(null);
  let researchProject = $state<string | null>(null);
  let researchWaiting = $state(false);
  let researchResume: ResumeWatcher | null = null;

  onMount(() => {
    researchResume = watchForResumableTurns({
      sessionId: () => researchSession,
      hasParkedTurn: () => researchWaiting && !researching && research !== null,
      onResume: async (turn) => {
        if (research === null || researching) return;
        researching = true;
        researchError = null;
        try {
          const response = await api.resumeAfterApproval(turn.approval_id);
          await recordResearchResponse(response, research.question);
        } catch (error) {
          if (error instanceof ApiError && alreadyResumedElsewhere(error.reasonCode)) {
            researchWaiting = false;
            researchError = "Continued in another tab. Open this conversation in Chats to see the result.";
          } else {
            researchError = recoveryFailure("Research could not continue", "The recorded decision is kept.", "Open the conversation in Chats to continue.", error);
          }
        } finally {
          researching = false;
          if (researchWaiting) researchResume?.checkNow();
        }
      },
    });
    return () => researchResume?.stop();
  });

  /**
   * The pages that research turn actually read, openable here.
   *
   * The findings were the model's prose and nothing else. The turn *recorded*
   * its sources all along — every governed read enters the turn-source ledger,
   * which is what Chat's citation chips are drawn from — so the only thing
   * missing was the strip. Without it, opening the page a reference came from
   * meant leaving Design for the conversation the turn happened to run in.
   *
   * Two claims, kept apart exactly as `SourceChips` keeps them elsewhere: the
   * ledger is a fact about what the runtime read, and a citation is the model's
   * own claim about which sentence rests on which page.
   */
  let researchSources = $state<TurnSourceView[]>([]);

  /*
   * Research the owner has turned into references. Building one
   * sends nothing: each is sent with a prompt only once its own box is ticked,
   * and then as its own audited argument rather than pasted into the prompt.
   */
  let references = $state<DesignReference[]>([]);
  const referenceLimitReached = $derived(references.length >= MAX_REFERENCES);
  const researchAlreadyReferenced = $derived(
    research !== null && references.some((reference) => reference.key === research!.turnId),
  );

  function useResearchAsReference() {
    if (research === null || referenceLimitReached || researchAlreadyReferenced) return;
    const reference = referenceFromResearch(
      research.question,
      research.answer,
      researchSources,
      citedSourceIds(research.answer, researchSources),
      research.turnId,
    );
    if (reference !== null) references = [...references, reference];
  }
  let openSourceId = $state<string | null>(null);
  let openSource = $state<TurnSourceExcerptView | null>(null);
  let openSourceLoading = $state(false);

  function closeSource() {
    openSourceId = null;
    openSource = null;
    openSourceLoading = false;
  }

  async function showSource(source: TurnSourceView, quote = "") {
    if (researchSession === null || !source.openable) return;
    if (openSourceId === source.source_id) {
      closeSource();
      return;
    }
    openSourceId = source.source_id;
    openSource = null;
    openSourceLoading = true;
    try {
      const resolved = await api.turnSourceExcerpt(
        researchSession,
        source.turn_id,
        source.source_id,
        quote,
      );
      if (openSourceId === source.source_id) openSource = resolved;
    } catch {
      // A passage that will not resolve costs the panel, never the findings.
      if (openSourceId === source.source_id) openSource = null;
    } finally {
      if (openSourceId === source.source_id) openSourceLoading = false;
    }
  }
  const readiness = $derived(readReadiness());


  /** Said before the press, through the helper every other gated surface uses. */
  const block = $derived(
    runtimeBlock(
      gates.find((gate) => gate.capability === "image_generation"),
      "Image generation",
    ),
  );

  /**
   * Every image model any connected provider declares — one entry per model,
   * not per provider.
   *
   * This is a *model* picker, which is what the surface always needed and did
   * not have: the previous control listed providers, so a provider offering two
   * image models could only ever expose one of them. Which providers are
   * configured for chat has no bearing on it — a profile appears here if and
   * only if it declares a model that draws.
   */
  const localProfile = $derived(view?.local_profile);
  const imageSources = $derived([
    ...(localProfile ? [localProfile] : []),
    ...(models?.profiles ?? []).filter(isReachableProfile),
  ]);
  const imageChoices = $derived(
    imageSources.flatMap((profile) =>
      imageCandidates(profile.image_models ?? []).map((model) => ({
        key: `${profile.profile_id}::${model}`,
        profileId: profile.profile_id,
        provider: profile.provider,
        model,
      })),
    ),
  );

  /** The pick, as the shared model control binds it; both empty is the first. */
  let imageProfile = $state("");
  let imageModel = $state("");
  /** The same models as the profiles that control lists. `configured` is about
   * the profile's chat model, so it says nothing of the one that draws. */
  const imageProfiles = $derived(
    imageChoices.map((item) => ({
      ...imageSources.find((profile) => profile.profile_id === item.profileId)!,
      model: item.model,
      served_model_name: null,
      configured: true,
    })),
  );

  /**
   * Design remembers its own model.
   *
   * Every other Work surface did. Design's picker started on whatever happened
   * to be first in the list of image models on every load, so an owner with two
   * connected image providers re-chose on every visit, and the choice they made
   * last time was not stored anywhere to re-choose *from*. It is a preference
   * like Chat's and Build's: it decides where the picker starts, and the
   * request still names the exact profile and model that readiness judges.
   */
  const choice = $derived(
    imageChoices.find((item) => item.profileId === imageProfile && item.model === imageModel) ??
      imageChoices[0] ??
      null,
  );

  /**
   * What the chosen provider's governed path does, from the runtime.
   * A host that predates the field makes no claim, so nothing is withdrawn.
   */
  const providerOps = $derived.by(() => {
    const declared = view?.operations;
    if (declared === undefined || choice === null) return null;
    return declared[choice.provider] ?? [];
  });
  const variationsOffered = $derived(providerOps === null || providerOps.includes("variations"));
  const variations = $derived(selectedId === null && variationsOffered ? asked.count : 1);

  /**
   * The same composer grammar as Chat and Build.
   *
   * The bar holds the same controls, and none of Design's own: the shape and
   * the number of pictures are said in the prompt (`imageRequest.ts`).
   *
   * The menus are deliberately short, and short *honestly*. * describes edit, variations, outpaint, reference images and version compare;
   * of those, **edit and variations are implemented** — the governed endpoint
   * takes a source generation and a count, and this composer sends
   * both. Outpaint and
   * reference images have no governed path and are therefore absent rather than
   * present and inert, which is the review's own acceptance test: "every exposed
   * composer action reaches an actual backend/runtime path or is omitted".
   */
  const HANDLED = new Set([
    "import-image",
    "templates",
    "set-project",
    // The research reads. They are handled here — not routed away to another
    // page — because this view really runs them, which is the test the composer
    // registry applies to every entry it draws.
    "web-search",
    "web-read",
    "web-extract",
    "weather",
  ]);
  const addItems = $derived(composerMenu("add", "design", gates, HANDLED, readiness));
  const toolItems = $derived(composerMenu("tools", "design", gates, HANDLED, readiness));

  // Where the prompt goes, for the image model that will draw it.
  const dataLocation = $derived.by(() => {
    const profile = imageSources.find((entry) => entry.profile_id === choice?.profileId);
    return choice === null || profile === undefined ? null : inferenceLocation(profile, choice.model);
  });

  /** The parameters this press will use, as one inspectable line. */
  /**
   * The Work project, named here as it is in Chat and Build.
   *
   * Design's research turns run inside this project like any other governed
   * turn, and a generated picture carries `project_id`, so it is
   * filed against the project the composer names.
   */
  const project = $derived(
    (projects?.projects ?? []).find((entry) => entry.project_id === workProject()) ?? null,
  );

  const contextFacts = $derived([
    ...(project !== null
      ? [
          /*
           * The link goes to this project, not to the list of
           * them. Naming the project and then opening a page where the owner
           * has to find it again is the weak return path the review names; the
           * id is already here, so the link can carry it.
           */
          {
            label: "Project",
            value: `${project.name} — research and generated images are filed here`,
            short: project.name,
            href: `#/projects?project=${encodeURIComponent(project.project_id)}`,
            action: "Open project work",
          },
        ]
      : [
          /*
           * The destination is stated before Generate even when
           * there is no project. Saying nothing let "no project" read as "the
           * project I had open last", and a picture filed nowhere is a real,
           * visible place: Unfiled. Choosing one is under `+`.
           */
          {
            label: "Filed in",
            value: "Unfiled — this picture belongs to no project. Choose one under +.",
            short: "Unfiled",
          },
        ]),
    ...(choice !== null
      ? [
          {
            label: "Model",
            value: `${providerName(choice.provider)} · ${modelName(choice.model)}`,
          },
        ]
      : []),
  ]);

  const RESEARCH_ASKS: Record<string, string> = {
    "web-search": "Find public visual references for: ",
    "web-read": "Read this page and describe what it shows: ",
    "web-extract": "Extract the reference details from this page: ",
    weather: "What are the current conditions and light like in: ",
  };

  /** Open state for the project chooser the `+` menu reveals, as in Chat. */
  let projectPickerOpen = $state(false);

  let importEl = $state<HTMLInputElement>();

  function runComposerAction(id: string) {
    if (id === "import-image") {
      importEl?.click();
      return;
    }
    if (id === "templates") {
      templatesOpen = !templatesOpen;
      return;
    }
    if (id === "set-project") {
      // Chosen here rather than on another page. Sending the owner to
      // Projects to pick one and back again is the re-choosing this item exists
      // to remove.
      projectPickerOpen = !projectPickerOpen;
      return;
    }
    const ask = RESEARCH_ASKS[id];
    if (ask !== undefined) void runResearch(ask);
  }

  /**
   * Run one research turn on the `design` surface.
   *
   * The composer's text is the subject; an empty composer is not a question, so
   * it asks for one rather than sending a bare verb to a model. The turn keeps
   * its own session so a second question continues the first — research is
   * iterative, and a fresh session each time would throw away what was just
   * established.
   */
  async function runResearch(ask: string) {
    retryResearch = null;
    researchOutcomeUnknown = false;
    const subject = draft.text.trim();
    if (!subject) {
      researchError = "Describe what to research in the composer first.";
      research = null;
      return;
    }
    if (researching) return;
    if (researchWaiting) {
      researchError = "Research is waiting for a decision. Open Approvals to continue.";
      return;
    }
    const nextProject = project?.project_id ?? null;
    if (nextProject !== researchProject) researchSession = null;
    researchProject = nextProject;
    researching = true;
    researchError = null;
    try {
      const body = {
        text: ask + subject,
        surface: "design" as const,
        ...(nextProject ? { project_id: nextProject } : {}),
        ...(researchSession ? { session_id: researchSession } : {}),
      };
      // Streamed, so the findings are written in front of the owner (and the
      // status line says what is being read) instead of a "Reading sources…"
      // line that sits still for the whole turn. A host without the stream
      // route answers the same request in one piece.
      let response: AgentResponse | null = null;
      let streamError: string | null = null;
      researchEvents = [];
      try {
        await streamPrompt(body, (event) => {
          if (event.kind === "final" && event.response !== null) response = event.response;
          else if (event.kind === "error") streamError = event.text || "The research turn failed.";
          else researchEvents.push(event);
        });
      } catch (error) {
        if (!(error instanceof ApiError && [404, 405].includes(error.status) && researchEvents.length === 0)) throw error;
        response = await api.submitPrompt(body);
      }
      if (response === null) throw new Error(streamError ?? "The research answer did not arrive.");
      await recordResearchResponse(response, subject);
    } catch (error) {
      const refused = error instanceof ApiError && [400, 401, 403, 422, 429].includes(error.status);
      if (refused) retryResearch = { ask, subject, projectId: nextProject };
      researchOutcomeUnknown = !refused;
      researchError = recoveryFailure(
        refused ? "The research request was refused" : "The research result could not be confirmed",
        "Your brief and previous sources are kept.",
        refused ? "Check the model or request, then try again." : "Check Chats for the result before sending the request again.",
        error,
      );
    } finally {
      researching = false;
      if (researchWaiting) researchResume?.checkNow();
    }
  }

  async function recordResearchResponse(response: AgentResponse, subject: string) {
      researchSession = response.session_id ?? researchSession;
      researchWaiting = response.status === "needs_approval";
      research = {
        question: subject,
        answer: response.message ?? "",
        turnId: response.turn_id ?? "",
      };
      // Read after the answer, and scoped to this turn. A failure
      // here loses the chips and never the findings: provenance for an answer
      // that has already arrived must not be able to take the answer with it.
      closeSource();
      researchSourcesNote = null;
      try {
        const ledger = await api.sessionSources(researchSession ?? "");
        researchSources = sourcesForTurn(ledger.sources, response.turn_id);
      } catch (error) {
        researchSources = [];
        // The findings stay; say that their pages could not be listed.
        researchSourcesNote = recoveryFailure(
          "The pages this research read could not be listed",
          "The findings are kept; they cannot be opened as sources here.",
          "Open the conversation in Chats to see its sources.",
          error,
        );
      }
  }

  /**
   * Oldest first, the way every other transcript in the product reads. The API
   * answers newest-first because it was written for a gallery.
   */
  /**
   * The project a link arrived with, and the asset it named.
   *
   * A project's image strip had no per-asset action and one generic
   * `#/design` link, so an owner who had just been looking at a picture in a
   * project had to search the whole account's Design history to find it again.
   * Both are coordinates: the gallery behind them is owner-scoped on the
   * server, so an id belonging to somebody else resolves to nothing.
   */
  const arrivedWith = $state(routeStateFromHash(window.location.hash));
  const all = $derived([...(view?.generations ?? [])].reverse());
  /**
   * The project the canvas was scoped to, named. Resolved from the owner's own
   * project list rather than from the gallery, which carries the id and not the
   * name — a filter chip reading `proj_a1b2c3` would be the same defect this
   * change is about, one surface along.
   */
  let scopedProjectName = $state<string | null>(null);
  /** The filter is on whenever a project arrived, named or not. */
  const scoped = $derived(arrivedWith.projectId !== null);
  const turns = $derived(
    arrivedWith.projectId === null
      ? all
      : all.filter((generation) => generation.project_id === arrivedWith.projectId),
  );
  /**
   * Once output exists, the three newest pictures sit above the
   * composer as 56 px thumbnails, so the revision just made and the two before
   * it are one click from the canvas without opening the gallery.
   */
  const revisions = $derived(turns.filter((generation) => generation.has_image).slice(0, 3));
  const usingLocalImage = $derived(choice !== null && choice.profileId === localProfile?.profile_id);
  const generationSubject = $derived(usingLocalImage ? null : selectedId);
  const primaryAction = $derived(designPrimaryAction(generationSubject, variations));

  const REASONS: Record<string, string> = {
    disabled_by_capability_gate:
      "Image generation is turned off. Turn it on in Permissions.",
    model_connection_required:
      "That provider is not connected. Connect it on the Models page.",
    image_connection_origin_mismatch:
      "That connection is saved for another endpoint, so its key is not sent to the provider's image service.",
    hosted_provider_requires_explicit_policy:
      "Hosted models are turned off for this account. Turn them back on in Permissions.",
    image_provider_credential_missing:
      "No credential is saved for that provider. Connect it on the Models page.",
    image_model_missing: "That provider has no image model named for it.",
    image_refused_by_provider: "The provider refused this prompt under its own policy.",
    image_too_large: "The provider returned an image larger than this workspace stores.",
    prompt_too_long: "That prompt is too long.",
    image_response_missing_data: "The provider answered without an image.",
    image_response_not_base64: "The provider's image could not be decoded.",
    local_image_runtime_missing: "Install the local image engine and all three model files on the host.",
    local_image_runtime_failed: "The local image engine stopped before returning an image.",
    local_image_stopped: "You stopped this image before it finished.",
    local_image_runtime_timed_out: "The local image engine did not finish in time.",
    not_authorized_human: "Only you can generate an image.",
  };

  function readable(code: string | null): string {
    if (!code) return "Refused";
    if (REASONS[code]) return REASONS[code];
    if (code.startsWith("redirect_refused:"))
      return "The provider answered with a redirect, which Raiker does not follow.";
    if (code.startsWith("image_provider_unsupported"))
      return "That provider has no governed image endpoint in this build.";
    if (code.startsWith("unsupported_size:")) return "That size is not offered.";
    if (code.startsWith("http_error:"))
      return `The provider answered with an error (${code.split(":")[1]}).`;
    if (code.startsWith("fetch_failed")) return "The provider could not be reached.";
    return code;
  }

  async function toLatest() {
    await tick();
    // With no images yet the page is a start screen: it opens at its heading.
    if (threadEl && turns.length > 0) threadEl.scrollTop = threadEl.scrollHeight;
  }

  /** What was just asked for is the last thing in the thread, so show it being made. */
  async function toPlaceholder() {
    await tick();
    if (threadEl) threadEl.scrollTop = threadEl.scrollHeight;
  }

  async function load() {
    try {
      view = await api.images();
      loadError = null;
      if (view.sizes.length && !view.sizes.includes(defaultSize)) defaultSize = view.sizes[0];
    } catch (error) {
      loadError = recoveryFailure("Image history could not be read", "The displayed history may be out of date.", "Retry Design to refresh it.", error);
    }
    // Neither of these may take the page down: the thread is still readable
    // without them, and a failed gate read must not be reported as a refusal.
    try {
      gates = await api.capabilityGates();
      gatesRead = "read";
    } catch {
      gates = [];
      gatesRead = "failed";
    }
    // From the shared snapshot, so configuring a search provider
    // elsewhere reaches this still-mounted view without a reload.
    await refreshReadCapabilities();
    try {
      models = await api.models();
      modelsError = null;
      if (!imageProfile && imageChoices.length) {
        // The remembered choice first, and only then the head of the list. A
        // model that is no longer connected is not restored: falling back to
        // the first available one is right here, because a Design turn cannot
        // run at all without an image model and there is nothing to explain.
        const remembered = await surfaceModel("design");
        const restored = remembered
          ? imageChoices.find(
              (item) =>
                item.profileId === remembered.profileId && item.model === remembered.model,
            )
          : undefined;
        imageProfile = restored?.profileId ?? "";
        imageModel = restored?.model ?? "";
      }
    } catch (error) {
      models = null;
      modelsError = recoveryFailure("Image models could not be read", "Model availability is unknown.", "Retry Design to check connected models.", error);
    }
    await toLatest();
  }

  async function generate() {
    if (!draft.text.trim() || choice === null || busy || importing || (starterNeedsImage && selectedId === null) || block.kind !== "none") return;
    const sentDraft = draft;
    const sentText = sentDraft.text;
    const madeFrom = variations > 1 ? asked.prompt : sentText.trim();
    const count = making = variations;
    const shape = usingLocalImage ? "1024x1024" : size;
    busy = true;
    generatingPrompt = sentText.trim();
    // It is in the thread now; the box is free, and comes back if this fails.
    sentDraft.text = "";
    madeIn = null;
    const startedAt = performance.now();
    dropKeyboard();
    void toPlaceholder();
    failure = null;
    // What this request made, so it can be put on the canvas
    // rather than at the top of a list. Declared out here because the reload
    // that finds it happens in `finally`, after a refusal as well as a success.
    let made: string | null = null;
    try {
      const created = await api.generateImage({
        profile_id: choice.profileId,
        // Without "three versions of", when three are really asked for: each
        // picture would otherwise be drawn as a sheet of three.
        prompt: madeFrom,
        size: shape,
        model: choice.model,
        // The subject, when one is on the canvas. Its absence is what makes
        // this a plain generation rather than an edit, which is also what the
        // button has been saying.
        ...(generationSubject ? { source_generation_id: generationSubject } : {}),
        ...(count > 1 ? { variations: count } : {}),
        ...(project ? { project_id: project.project_id } : {}),
        ...(referencesToSend(references).length > 0
          ? { references: referencesToSend(references) }
          : {}),
      });
      made = created.generation_id;
      madeIn = Math.round(performance.now() - startedAt);
    } catch (error) {
      if (sentDraft.text === "") sentDraft.text = sentText;
      // An owner's own stop has one outcome, so it is not reported as a doubt.
      failure = error instanceof ApiError && error.reasonCode === "local_image_stopped"
        ? "You stopped this image before it finished. Your prompt is kept here."
        : recoveryFailure("Image generation was not confirmed", "Your prompt is kept here; an image may already exist.", "Check image history before generating again.", error) + (error instanceof ApiError ? " " + readable(error.reasonCode ?? null) : "");
    } finally {
      busy = false;
      // Reloaded either way: a refusal is recorded, so the thread is where the
      // owner reads what happened even when this attempt failed.
      await load();
      /*
       * The picture just made is the current work.
       *
       * Every generation went to the top of the history and nothing was
       * selected, so the canvas an owner had been composing on emptied itself
       * at the moment their request succeeded, and the result they asked for
       * arrived as the first row of a list that grows all day. Putting it on
       * the canvas is what keeps "the selected artifact and prompt central"
       * true after the twentieth image as well as the first.
       *
       * Only a picture. A refusal is recorded as a generation too, and a
       * refusal has nothing to put on a canvas — it is read in the history,
       * where its reason is.
       */
      if (made !== null) {
        const generation = (view?.generations ?? []).find(
          (item) => item.generation_id === made,
        );
        if (generation?.has_image) selectedId = generation.generation_id;
      }
    }
  }

  /**
   * Where a picture was filed, by the project's name, or
   * Unfiled. A project this owner can no longer see is named as such rather
   * than as Unfiled, because the row does say where it was filed.
   */
  function filedIn(projectId: string | null): string {
    if (!projectId) return "Unfiled";
    return (
      (projects?.projects ?? []).find((entry) => entry.project_id === projectId)?.name ??
      "A project not in your list"
    );
  }

  /** The last lifecycle failure, said once above the canvas. */
  let lifecycleNotice = $state<string | null>(null);

  /**
   * Put a picture away. It leaves the canvas and the gallery
   * and waits in Recently deleted; nothing is removed for good here.
   */
  async function deleteAsset(generationId: string) {
    lifecycleNotice = null;
    /*
     * A picture placed in a design is asked about before it is put
     * away. The design keeps its layer either way; it shows the picture as
     * missing (and Check says so) until the picture is restored.
     */
    try {
      const usage = await contract.readDesignAssetUsage(generationId);
      if (
        usage.documents.length > 0 &&
        !(await askConfirm({
          title: "Put it in Recently deleted anyway?",
          body:
            `This picture is placed in ${usage.documents.map((doc) => `“${doc.title}”`).join(", ")}. ` +
            "Those designs keep the layer and show it as missing until you restore the picture.",
          confirmLabel: "Put in Recently deleted",
        }))
      )
        return;
    } catch {
      // The usage read is a courtesy; a failure must not block the owner's delete.
    }
    try {
      await api.deleteImage(generationId);
      if (selectedId === generationId) selectedId = null;
    } catch (error) {
      lifecycleNotice = recoveryFailure("Deleting the image was not confirmed", "The image may already be in Recently deleted.", "Check Recently deleted before deleting again.", error);
    }
    await load();
  }

  async function restoreAsset(generationId: string) {
    lifecycleNotice = null;
    try {
      await api.restoreImage(generationId);
    } catch (error) {
      lifecycleNotice = recoveryFailure("Restoring the image was not confirmed", "The image may already be restored.", "Check image history and Recently deleted before retrying.", error);
    }
    await load();
  }

  /**
   * Go back to an earlier version. The server makes a new
   * version on top of the one being looked at; nothing in the history moves.
   */
  async function revertAsset(headId: string, toId: string): Promise<void> {
    lifecycleNotice = null;
    try {
      const answer = await api.revertImage(headId, toId);
      await load();
      selectedId = answer.generation.generation_id;
    } catch (error) {
      lifecycleNotice = recoveryFailure("Restoring the image version was not confirmed", "A new version may already exist.", "Check the version history before bringing it back again.", error);
      await load();
    }
  }

  async function purgeAsset(generationId: string) {
    lifecycleNotice = null;
    try {
      await api.purgeImage(generationId);
    } catch (error) {
      lifecycleNotice = recoveryFailure("Permanently deleting the image was not confirmed", "The image may already be removed.", "Check Recently deleted before retrying permanent deletion.", error);
    }
    await load();
  }

  function onKeydown(event: KeyboardEvent) {
    if (isSendKeystroke(event, uiPrefs.sendKey)) {
      event.preventDefault();
      if (voiceActive) return;
      void generate();
    }
  }

  onMount(async () => {
    void api.speechRuntime().then(({ runtime }) => {
      speechRuntime = runtime.effective;
      speechCloudLabel = runtime.cloud_label ?? "";
      speechCloudProfile = runtime.cloud_profile_id ?? "";
    }).catch(() => {});
    await load();
    if (arrivedWith.projectId !== null) {
      try {
        const list = await api.projects();
        scopedProjectName =
          list.projects.find((project) => project.project_id === arrivedWith.projectId)?.name ??
          null;
      } catch {
        // Supplementary: the filter still holds and the chip says so without a
        // name, rather than the surface failing over a label.
        scopedProjectName = null;
      }
    }
    // Selected only if it is genuinely in this owner's gallery. An asset that
    // was deleted, failed, or never belonged to them selects nothing and leaves
    // the surface usable, rather than pointing at something that is not there.
    const named = arrivedWith.assetId;
    if (named !== null && (view?.generations ?? []).some((g) => g.generation_id === named)) {
      selectedId = named;
    }
  });
</script>

<!-- The Work contract. Design shares its terms with Chat and Build
     and differs in its object: an asset is looked at, so it takes the middle
     density rather than the transcript's air or the workbench's pack. -->
<div
  class="design"
  data-work-surface={surface.mode}
  data-primary-object={surface.primaryObject}
  data-density={surface.density}
  style={`--surface-gap:${densityGap(surface.density)}`}
>
  <div class="mode-switch">
    <TabStrip
      tabs={[
        { id: "images", label: "Images · Preview" },
        { id: "documents", label: "Documents" },
      ]}
      selected={mode}
      onselect={(id: string) => {
        mode = id as "images" | "documents";
        // A picture imported under Documents is in the gallery now; read it
        // again rather than show the list from before the switch.
        if (mode === "images") void load();
      }}
      label="Design layer"
    />
  </div>
  {#if mode === "documents"}
    <div class="thread" id="panel-documents" role="tabpanel" aria-labelledby="tab-documents">
      <DesignDocuments {projects} />
    </div>
  {:else}
  <div class="thread" id="panel-images" role="tabpanel" aria-labelledby="tab-images" bind:this={threadEl}>
    <!-- Image generation is a Preview until a hosted image
         provider round trip is recorded. Said once, at the top. -->
    <p class="preview-note" data-testid="image-preview-note">
      <span class="badge tone-warn">Preview</span>
      Images made on this computer are tested end to end. Hosted image providers are not yet, in this beta.
    </p>
    {#if modelsError || loadError}
      <div class="notice notice-danger" role="alert">{modelsError ?? loadError}
        <button type="button" class="btn btn-sm" onclick={load}>Retry Design</button>
      </div>
    {/if}
    {#if lifecycleNotice !== null}
      <p class="notice" role="alert">{lifecycleNotice}</p>
    {/if}
    <!-- When a project sent the owner here, the canvas says so
         and offers the way out. A filter nobody can see is a canvas that looks
         like it has lost work. -->
    {#if scoped}
      <p class="scope-chip" role="status">
        <Icon name="folder" size="sm" />
        <span
          >Showing images from {scopedProjectName ?? "one project"} · {turns.length}
          {turns.length === 1 ? "image" : "images"}</span
        >
        <a href="#/design">Show all images</a>
      </p>
    {/if}

    <!-- The region that holds this surface's object, as its own
         component. What Design shows *is* the asset, so how an asset is
         presented lives in one file rather than in the middle of the view. -->
    {#if view !== null && turns.length === 0 && !loadError}
      <DesignStarters onchoose={chooseStarter} editAvailable={providerOps?.includes("edit") === true} />
      {#if (view.deleted ?? []).length > 0}
        <DesignCanvasRegion turns={turns} loading={false} {readable} bind:selectedId deleted={view.deleted} {filedIn} onrestore={restoreAsset} onpurge={purgeAsset} />
      {/if}
    {:else if !loadError || view !== null}
    <DesignCanvasRegion
      turns={turns}
      loading={view === null && !loadError}
      loadError={view === null ? loadError : null}
      {readable}
      sizedProviders={view?.sized_providers}
      bind:selectedId
      deleted={view?.deleted ?? []}
      {filedIn}
      ondelete={deleteAsset}
      onrestore={restoreAsset}
      onpurge={purgeAsset}
      onrevert={revertAsset}
    />
    {/if}
    {#if busy}
      <!-- The image being made has a place on the canvas from the moment it is
           asked for: a sized placeholder with the prompt, instead of only a
           disabled button. Replaced by the image when the thread reloads. -->
      <figure class="generating-tile" role="status" aria-live="polite" data-testid="design-generating">
        <div class="generating-shape" style={`aspect-ratio: ${generatingAspect}`}><span class="generating-sheen"></span></div>
        <figcaption>
          <span class="generating-label">{selectedId ? "Editing the image" : making > 1 ? `Making ${making} images` : "Making the image"}…</span>
          <span class="generating-prompt">{generatingPrompt}</span>
        </figcaption>
      </figure>
    {:else if madeIn !== null && uiPrefs.turnSummary}
      <p class="made-in" role="status">Made in {duration(madeIn)}</p>
    {/if}
  </div>

  {#if researching || research !== null || researchError !== null}
    <section class="research" aria-label="Design research" data-testid="design-research">
      <p class="research-head">
        <Icon name="globe" size="sm" />
        <span
          >Research{#if research !== null}: {research.question}{/if}</span
        >
        {#if research !== null || researchError !== null}
          <button
            type="button"
            class="research-close"
            onclick={() => {
              research = null;
              researchError = null;
              retryResearch = null;
              researchOutcomeUnknown = false;
              researchSources = [];
              closeSource();
            }}>Dismiss</button
          >
        {/if}
      </p>
      {#if researching}
        <div class="research-body research-answer">
          <TurnStatusLine events={researchEvents} streaming={true} />
          {#if researchStreamed !== ""}<Markdown text={researchStreamed} streaming />{/if}
        </div>
      {/if}
      {#if !researching && researchError}
        <p class="research-body error" role="alert">{researchError}</p>
        {#if retryResearch && retryResearch.subject === draft.text.trim() && retryResearch.projectId === (project?.project_id ?? null)}
          <button type="button" class="btn btn-soft btn-sm" onclick={() => { if (retryResearch) void runResearch(retryResearch.ask); }}>Retry research</button>
        {:else if researchOutcomeUnknown}
          <a class="btn btn-soft btn-sm" href={researchSession ? `#/new-chat?session=${encodeURIComponent(researchSession)}` : "#/work?tab=threads"}>Check Chats</a>
        {/if}
      {/if}
      {#if !researching && research !== null}
        <!-- The answer is model prose, so it renders the way Chat renders one;
             printed raw it showed the model's markdown as asterisks. -->
        <div class="research-body research-answer"><Markdown text={research.answer} /></div>
        {#if uiPrefs.turnSummary && researchSession !== null && research.turnId && !researchWaiting}
          <p class="research-body research-note"><TurnSpeed sessionId={researchSession} turnId={research.turnId} /></p>
        {/if}
        {#if researchSourcesNote}
          <p class="research-body research-note" role="status">{researchSourcesNote}</p>
        {/if}
        <!-- What the turn read, openable at the passage it used,
             without leaving Design for the conversation it ran in. -->
        {#if researchSources.length > 0}
          <SourceChips
            sources={researchSources}
            citedIds={citedSourceIds(research.answer, researchSources)}
            {openSourceId}
            onopen={(source) =>
              void showSource(
                source,
                sentenceAround(research?.answer ?? "", source.source_id),
              )}
          />
          {#if openSourceId !== null}
            <SourceExcerptPanel
              source={openSource}
              loading={openSourceLoading}
              onclose={closeSource}
            />
          {/if}
        {/if}
        <p class="research-use">
          <button
            type="button"
            class="btn btn-sm"
            disabled={referenceLimitReached || researchAlreadyReferenced}
            onclick={useResearchAsReference}
          >{researchAlreadyReferenced ? "Added as a reference" : "Use as a reference"}</button>
          {#if referenceLimitReached && !researchAlreadyReferenced}
            <span class="research-use-note">Up to {MAX_REFERENCES} references at a time.</span>
          {/if}
        </p>
        <p class="research-note">
          Research uses web sources. Image generation uses separate permissions.
        </p>
      {/if}
    </section>
  {/if}

  {#if revisions.length > 0}
    <ul class="revision-strip" aria-label="Latest pictures">
      {#each revisions as generation, index (generation.generation_id)}
        <li>
          <button
            type="button"
            class="revision"
            class:selected={selectedId === generation.generation_id}
            aria-pressed={selectedId === generation.generation_id}
            aria-label={index === 0 ? `Latest picture: ${generation.prompt}` : `Earlier picture: ${generation.prompt}`}
            title={generation.prompt}
            onclick={() => (selectedId = generation.generation_id)}
          >
            <img src={api.imageBytesUrl(generation.generation_id)} alt="" loading="lazy" width="56" height="56" />
          </button>
        </li>
      {/each}
    </ul>
  {/if}

  <Composer
    cardClass="design-composer"
    ariaLabel="Image composer"
    keepOpen={importing || projectPickerOpen || templatesOpen || voiceActive || references.length > 0 || starterNotice !== "" || failure !== null}
    inputId="design-prompt"
    bind:inputEl={promptEl}
    inputLabel="Describe the image"
    bind:value={draft.text}
    inputProps={{
      placeholder: "Describe what you want to create or edit...",
      title: sendHint(uiPrefs.sendKey).replace("to send", "to generate"),
      disabled: busy,
      onkeydown: onKeydown,
      onselect: trackPromptSelection,
      onkeyup: trackPromptSelection,
      onclick: trackPromptSelection,
    }}
    onsubmit={() => { if (!voiceActive) void generate(); }}
  >
    {#snippet left()}
      <!-- These sat outside the composer, under a "Workspace
           options" disclosure, as a loose row of pills; they are the composer's
           own controls, in the bar, in the order Chat and Build use. -->
      <!-- The same two entry points Chat and Build carry, so a
           person moving between the three Work modes finds the composer in the
           same shape each time. -->
      <ComposerActionMenu
        kind="add"
        items={addItems}
        disabled={busy}
        onchoose={runComposerAction}
      />
      <ComposerActionMenu
        kind="tools"
        items={toolItems}
        disabled={busy}
        onchoose={runComposerAction}
      />
      <ComposerContext facts={contextFacts} disabled={busy} />
      <!-- The same model control as Chat and Build, listing models that draw. -->
      <ModelPicker
        bind:profileId={imageProfile}
        bind:model={imageModel}
        profiles={imageProfiles}
        selectedProfile={imageProfiles[0] ?? null}
        loading={models === null && modelsError === null}
        onchosen={(profileId, chosen) => void rememberSurfaceModel("design", profileId, chosen)}
        onreset={() => void forgetSurfaceModel("design")}
        disabled={busy}
      />
    {/snippet}

    {#snippet above()}
      <!-- What stops Generate is said here, where Chat and Build say it, one
           thing at a time: first the permission, then the model. -->
      {#if gatesRead === "failed"}
        <SetupStrip>
          <strong>Raiker could not read its permissions, so Generate is off.</strong>
          {#snippet action()}<button type="button" onclick={() => void load()}>Try again</button>{/snippet}
        </SetupStrip>
      {:else if gatesRead === "read" && block.kind !== "none"}
        <SetupStrip>
          <strong>{block.reason}</strong>
          {#snippet action()}
            {#if block.href}<a href={block.href}>{block.linkLabel}</a>{/if}
          {/snippet}
        </SetupStrip>
      {:else if gatesRead === "read" && models !== null && modelsError === null && choice === null}
        <SetupStrip title="Chat models cannot draw. Connect a provider with an image model.">
          <strong>No model that can create images is connected.</strong>
          {#snippet action()}<a href="#/models">Set up image model</a>{/snippet}
        </SetupStrip>
      {/if}
      <!-- Opened from + (Import an image). -->
      <input
        bind:this={importEl}
        hidden
        aria-label="Import image"
        type="file"
        accept="image/png,image/jpeg,image/webp,image/gif"
        disabled={busy || importing}
        onchange={(event) => void importImage(event)}
      />
      {#if selectedId !== null && providerOps?.includes("edit")}
        <div class="quick-actions" role="group" aria-label="Edit the selected image">
          <button type="button" class="btn btn-sm" onclick={() => void chooseStarter({ name: "Make cinematic", prompt: "Make this image cinematic with dramatic lighting and composition.", needsImage: true })}>Make it cinematic</button>
          <button type="button" class="btn btn-sm" onclick={() => void chooseStarter({ name: "Change colours", prompt: "Change the colours in this image: ", needsImage: true })}>Change colours</button>
        </div>
      {/if}
      {#if references.length > 0}
        <!-- What may go with the prompt, and to whom. Unticked by
             default: a reference is sent only after the owner says so here,
             beside the name of the provider that would receive it. -->
        <ul class="references" aria-label="References">
          {#each references as reference (reference.key)}
            <li>
              <div class="reference-copy">
                <p class="reference-name">{reference.name}</p>
                <p class="reference-meta">
                  {reference.sources.length === 0
                    ? "No pages recorded"
                    : reference.sources.length === 1
                      ? "1 source page"
                      : `${reference.sources.length} source pages`}
                  · {reference.text.length} characters
                </p>
              </div>
              <label class="reference-consent">
                <input type="checkbox" bind:checked={reference.consented} disabled={busy} />
                Send with the prompt to {choice !== null ? providerName(choice.provider) : "the image provider"}
              </label>
              <button
                type="button"
                class="btn btn-ghost btn-sm"
                disabled={busy}
                aria-label={`Remove reference ${reference.name}`}
                onclick={() => (references = references.filter((item) => item.key !== reference.key))}
              >Remove</button>
            </li>
          {/each}
        </ul>
      {/if}
      {#if projectPickerOpen}
        <div class="project-choice" role="group" aria-label="Choose a project">
          <label for="design-project-choice">Project for this work</label>
          <select
            id="design-project-choice"
            class="bar-select"
            value={workProject()}
            onchange={(event) => {
              projectPickerOpen = false;
              const value = (event.currentTarget as HTMLSelectElement).value;
              carryWorkDraft(workProject(), value, "design");
              setWorkProject(value);
            }}
          >
            <option value="">No project — this work stands alone</option>
            {#each pickableProjects(projects, workProject()) as entry (entry.project_id)}
              <option value={entry.project_id}>{entry.name}</option>
            {/each}
          </select>
          <button
            type="button"
            class="btn btn-ghost btn-sm"
            onclick={() => (projectPickerOpen = false)}>Done</button
          >
        </div>
      {/if}
    {/snippet}

    {#snippet below()}
      {#if templatesOpen}
        <div class="templates" role="group" aria-label="Templates">
          <DesignStarters onchoose={(starter) => { templatesOpen = false; void chooseStarter(starter); }} editAvailable={providerOps?.includes("edit") === true} />
        </div>
      {/if}
    {/snippet}

    {#snippet right()}
      <VoiceDictationControl
        showPrivacy={false}
        draft={draft.text}
        selectionStart={promptSelectionStart}
        selectionEnd={promptSelectionEnd}
        runtime={speechRuntime}
        cloudLabel={speechCloudLabel}
        cloudProfile={speechCloudProfile}
        disabled={busy}
        onchange={onVoiceDraft}
        onactivechange={(active) => (voiceActive = active)}
      />
      <!-- The word names the act the press performs: Edit only
           while an asset is on the canvas. -->
      <SendButton
        label={primaryAction}
        busyLabel={busy ? "Working…" : ""}
        disabled={busy || voiceActive || importing || (starterNeedsImage && selectedId === null) || !draft.text.trim() || choice === null || block.kind !== "none"}
      />
    {/snippet}

    {#snippet footer()}
      <DataLocationLine location={dataLocation} />
      {#if starterNotice}<p role="status">{starterNotice}</p>{/if}
      {#if failure}<p class="error" role="alert">{failure}</p>{/if}
    {/snippet}

  </Composer>
  {/if}
</div>

<style>
  .quick-actions { display: flex; flex-wrap: wrap; gap: var(--space-2); }
  /* Never taller than leaves the prompt and some of the page in view. */
  .templates { max-height: 40vh; overflow-y: auto; }
  .revision-strip { display: flex; gap: var(--space-2); list-style: none; margin: var(--space-2) auto; padding: 0; width: min(100%, var(--conversation-measure)); }
  .revision { display: block; width: 56px; height: 56px; padding: 0; border: 1px solid var(--border); border-radius: var(--r-sm); overflow: hidden; background: var(--sunken); cursor: pointer; }
  .revision img { display: block; width: 100%; height: 100%; object-fit: cover; }
  .revision:hover { border-color: var(--border-strong); }
  .revision.selected { border-color: var(--accent); box-shadow: 0 0 0 1px var(--accent); }
  .mode-switch { margin: 0 0 var(--space-3); }
  /* The canvas saying which project it is scoped to. */
  .scope-chip {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    margin: 0 0 var(--space-3);
    padding: 6px 10px;
    border: 1px solid var(--border);
    border-radius: var(--r-sm);
    background: var(--sunken);
    color: var(--text-2);
    font-size: var(--text-xs);
  }
  .scope-chip a { margin-left: auto; color: var(--accent); }
  .research {
    margin: 0 0 var(--space-3);
    padding: var(--space-3);
    border: 1px solid var(--border);
    border-radius: var(--r-md);
    background: var(--sunken);
  }
  .research-head {
    display: flex;
    align-items: center;
    gap: 0.4rem;
    margin: 0 0 0.35rem;
    color: var(--text-2);
    font-size: var(--text-xs);
    font-weight: 500;
  }
  .research-close {
    margin-left: auto;
    background: none;
    border: 0;
    padding: 0;
    font: inherit;
    color: var(--accent);
    cursor: pointer;
    text-decoration: underline;
  }
  .research-body { margin: 0; color: var(--text-1); white-space: pre-wrap; }
  .research-body.error { color: var(--danger); }
  .research-answer { white-space: normal; }
  .research-note { margin: 0.4rem 0 0; color: var(--text-3); font-size: var(--text-xs); }
  /* The same shape Chat's chooser uses, for the same reason: it opens in flow
     between the prompt and the bar rather than as a popover over the text. */
  .research-use {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2);
    margin: var(--space-2) 0 0;
  }
  .research-use-note {
    font-size: var(--text-xs);
    color: var(--text-3);
  }
  .references {
    list-style: none;
    margin: 0 0 var(--space-2);
    padding: 0;
    display: grid;
    gap: var(--space-2);
  }
  .references li {
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto auto;
    align-items: center;
    gap: var(--space-2) var(--space-3);
    padding: var(--space-2) var(--space-3);
    border: 1px solid var(--border);
    border-radius: var(--r-md);
    background: var(--sunken);
  }
  .reference-copy {
    min-width: 0;
  }
  .reference-name {
    margin: 0;
    font-size: var(--text-sm);
    color: var(--text-1);
    overflow-wrap: anywhere;
  }
  .reference-meta {
    margin: 0;
    font-size: var(--text-2xs);
    color: var(--text-3);
  }
  .reference-consent {
    display: inline-flex;
    align-items: center;
    gap: 0.35rem;
    font-size: var(--text-xs);
    color: var(--text-2);
  }
  .project-choice {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    flex-wrap: wrap;
    margin: 0 0 var(--space-2);
  }
  .project-choice label { color: var(--text-2); font-size: var(--text-sm); }
  .project-choice select { min-width: 12rem; }

  /* The same frame Chat uses: the thread takes the room the shell gives it and
     scrolls, the composer stays on the floor of the page. */
  .design {
    display: flex;
    flex-direction: column;
    height: var(--content-h);
    min-height: 0;
  }
  .thread {
    flex: 1;
    /* Hidden labels inside are placed against this, not against the page, which
       they would otherwise make as tall as the whole transcript. */
    position: relative;
    min-height: 0;
    overflow-y: auto;
  }
  /* The prompt reads as the thing you said, in the same bubble grammar as a
     Chat message, so the pairing is legible without a label on either half. */
  .notice { color: var(--text-2); }

  .preview-note { display:flex; align-items:center; gap:var(--space-2); margin:0 0 var(--space-2); color:var(--text-3); font-size:var(--text-xs); }
  .generating-tile {
    margin: var(--space-3) 0;
    max-width: 22rem;
    display: grid;
    gap: var(--space-2);
    animation: raiker-enter var(--motion-enter, 200ms) var(--ease-enter, ease-out) both;
  }
  .generating-shape {
    position: relative;
    overflow: hidden;
    width: 100%;
    max-height: 22rem;
    border: 1px solid var(--border);
    border-radius: var(--r-lg);
    background: var(--surface);
  }
  .generating-sheen {
    position: absolute;
    inset: 0;
    background: linear-gradient(110deg, transparent 30%, var(--accent-soft) 50%, transparent 70%);
    background-size: 220% 100%;
    animation: generating-sweep 1.6s linear infinite;
  }
  @keyframes generating-sweep {
    from { background-position: 120% 0; }
    to { background-position: -120% 0; }
  }
  .generating-tile figcaption { display: grid; gap: 0.15rem; font-size: var(--text-sm); }
  .generating-label { color: var(--text-2); font-weight: 500; }
  .generating-prompt {
    color: var(--text-3);
    overflow: hidden;
    display: -webkit-box;
    -webkit-line-clamp: 2;
    line-clamp: 2;
    -webkit-box-orient: vertical;
  }
  @media (prefers-reduced-motion: reduce) {
    .generating-sheen, .generating-tile { animation: none; }
  }
  .made-in { margin: var(--space-2) 0 0; color: var(--text-3); font-size: var(--text-xs); font-variant-numeric: tabular-nums; }
</style>
