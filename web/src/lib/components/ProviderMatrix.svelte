<script lang="ts">
  import { leaveDialog } from "../dialogMotion";
  import { failure as describeFailure } from "../errorCopy";
  import { askConfirm } from "../confirm.svelte";
  /**
   * One row per model provider — the whole model-connection question on a single
   * screen.
   *
   * "Where should Raiker think?" must be answerable on the screen asking it, and
   * a list of profiles is empty until a profile has a concrete model. A row is
   * therefore the provider, not the profile, and it carries the two
   * things a provider needs:
   *
   *  - **On this machine** (llama.cpp, Ollama, LM Studio): nothing to
   *    authenticate, so the row *detects*. It asks the runtime what it is
   *    serving and puts the answer in a dropdown. A runtime that is not running
   *    says so; it does not offer an invented model name.
   *  - **With an API key** (the hosted provider, the chat-completions provider, OpenRouter, Ollama Cloud,
   *    Hugging Face, Gemini): the row takes the key, stores it through the same
   *    governed vault path the Models page uses, and *then* asks the provider
   *    for its catalogue. The dropdown is the provider's own answer — model
   *    names are never guessed, and a wrong key produces a stated failure rather
   *    than an empty box.
   *
   * Nothing here grants anything. Saving a credential and pinning a model are
   * both gate-manager actions enforced server-side, readiness is still measured
   * against the exact model before any work, and a key's value is never read
   * back — the row can only report that one is stored.
   */
  import { onDestroy } from "svelte";
  import { api } from "../api";
  import type { ModelProfile, ProviderModelList } from "../apiTypes";
  import { providerName } from "../format";
  import { modelName } from "../modelPresentation";
  import { providerErrorGuidance, unreachableProviderNote } from "../providerErrors";
  import {
    connectionRefusal,
    listCatalogue,
    refusedForWorkspace,
    removeConnection,
    saveConnection,
    saveWorkspace,
    type ConnectionRefusal,
  } from "../providerConnections";
  import Icon from "./Icon.svelte";
  import ProviderLogo from "./ProviderLogo.svelte";
  import SubscriptionSignIn from "./SubscriptionSignIn.svelte";
  import AvailableModels from "../views/models/AvailableModels.svelte";
  import { brand, providerNote } from "../views/models/providerBrands";

  let {
    profiles,
    chatProfiles = [],
    onselected,
    onchanged,
    oncatalogue,
    onselectable,
    openPickerFor = null,
    focus = "all",
    openProvider = null,
  }: {
    /** Open this provider's key box at once (a model found in another agent). */
    openProvider?: string | null;
    /** Every profile the registry publishes, from `GET /api/models`. */
    profiles: ModelProfile[];
    /**
     * The models this owner already keeps offered, from the same snapshot
     * (`chat_profiles`). Needed by the picker so its switches open showing what
     * is actually on, rather than all-off. Empty is a safe default:
     * the picker then opens with nothing selected, which is true of a provider
     * nobody has chosen from yet.
     */
    chatProfiles?: ModelProfile[];
    /** A model was pinned to a profile; the caller decides what that means next. */
    onselected?: (profileId: string, model: string) => void;
    /** Something that changes the model view was saved. */
    onchanged?: () => void;
    /**
     * What a provider said when its models were listed: `null` when
     * it listed them, else its reason code. Setup's recommendation reads it, so
     * it cannot call a key that lists nothing "connected".
     */
    oncatalogue?: (profileId: string, reasonCode: string | null) => void;
    /**
     * How many models each connected provider offers to choose from right now,
     * by profile id (a listed catalogue that is available; a provider that was
     * disconnected or refused drops to nothing). Setup reads it to know whether
     * there is a default to choose before moving on.
     */
    onselectable?: (counts: Record<string, number>) => void;
    /**
     * Open this profile's model picker as soon as its catalogue is
     * listed, so setup's "Choose a model" answers in one press instead of
     * revealing a second button with the same name.
     */
    openPickerFor?: string | null;
    /**
     * Which answer to "Where should I think?" opened this list. `account` shows
     * only accounts (a subscription and API keys), with each provider not yet
     * connected as a tile; `local` shows only this machine. `all` is the Models
     * page's view. Answer the question that was asked,
     * not every question at once.
     */
    focus?: "all" | "local" | "account";
  } = $props();

  /** The providers most owners have a key for, offered first as tiles. */
  const POPULAR_PROVIDERS = ["openai", "anthropic", "gemini", "openrouter"];
  /** The tile whose key box is open, in the `account` view. */
  let openKey = $state<string | null>(null);
  $effect(() => {
    if (openProvider === null) return;
    const row = rows.find((candidate) => candidate.kind === "key" && candidate.provider === openProvider);
    if (row) openKey = row.profileId;
  });
  let moreProviders = $state(false);

  /** The models kept offered for one profile, from the caller's snapshot. */
  const availableFor = (profileId: string) =>
    chatProfiles.filter((profile) => profile.profile_id === profileId).map((profile) => profile.model);

  /** Where a provider's key is issued. Shown as text, never fetched. */
  const KEY_SOURCE: Record<string, string> = {
    anthropic: "console.anthropic.com → API keys",
    openai: "platform.openai.com/api-keys",
    openrouter: "openrouter.ai/keys",
    "ollama-cloud": "ollama.com → Settings → Keys",
    huggingface: "huggingface.co/settings/tokens",
    gemini: "aistudio.google.com/apikey",
    deepseek: "platform.deepseek.com/api_keys",
    groq: "console.groq.com/keys",
    mistral: "console.mistral.ai/api-keys",
    xai: "console.x.ai → API keys",
    together: "api.together.ai/settings/api-keys",
    fireworks: "fireworks.ai/account/api-keys",
    "nvidia-nim": "build.nvidia.com → Get API key",
    cerebras: "cloud.cerebras.ai → API keys",
    zai: "z.ai/manage-apikey/apikey-list (GLM models)",
    moonshot: "platform.kimi.ai/console/api-keys (Kimi models)",
    qwen: "Alibaba Cloud Model Studio, Singapore region → API keys",
    minimax: "platform.minimax.io → API keys",
    perplexity: "console.perplexity.ai/project/keys",
  };

  /** What a local runtime is, in one line, so the row explains itself. */
  const LOCAL_SOURCE: Record<string, string> = {
    "llama.cpp": "GGUF files in the folders you approved, served by llama.cpp on this device.",
    ollama: "Whatever the Ollama service on this device has already pulled.",
    "lm-studio": "Whatever LM Studio has downloaded and is serving locally.",
    "openai-compatible": "Any OpenAI-compatible server you run — vLLM, TGI, a home-lab host.",
  };

  interface Row {
    /** The profile a selection is pinned to. */
    profileId: string;
    provider: string;
    label: string;
    /** How this row finds models. */
    kind: "gguf" | "detect" | "key" | "endpoint" | "subscription";
    source: string;
    /** True once a credential is stored for this profile. */
    connected: boolean;
    /** The model currently pinned to this profile, or "" for none. */
    pinned: string;
    /** Whether the service answered on this machine just now; null when not asked. */
    running: boolean | null;
    /** Whether the pinned model's last check passed. */
    ready: boolean;
  }

  // 2026-12-14 — type to filter. Twenty-odd providers are a wall; the owner
  // usually knows the name they want. Matches name, id and where the key lives.
  let providerQuery = $state("");
  const CONNECTS: Record<Row["kind"], string> = {
    detect: "On this computer · no key",
    gguf: "Model file on disk",
    endpoint: "Server address",
    subscription: "Existing subscription",
    key: "API key",
  };
  function groupHas(group: "local" | "subscription" | "key"): boolean {
    return shownRows.some((row) =>
      group === "local" ? row.kind === "gguf" || row.kind === "detect" || row.kind === "endpoint" : row.kind === group,
    );
  }

  // One row per provider. llama.cpp publishes four identical slot profiles (four
  // models can serve at once); the row is the provider, so it takes the first and
  // says so, rather than showing the same runtime four times.
  const rows = $derived.by<Row[]>(() => {
    const seen = new Set<string>();
    const built: Row[] = [];
    for (const profile of profiles) {
      if (seen.has(profile.provider)) continue;
      seen.add(profile.provider);
      const kind: Row["kind"] =
        profile.provider === "chatgpt-codex"
          ? "subscription"
          : profile.provider === "llama.cpp"
          ? "gguf"
          : profile.provider === "openai-compatible"
            ? "endpoint"
            : profile.local_only
              ? "detect"
              : "key";
      built.push({
        profileId: profile.profile_id,
        provider: profile.provider,
        label: providerName(profile.provider),
        kind,
        source:
          kind === "subscription"
            ? "Uses the ChatGPT subscription already signed in to the local Codex client. Raiker never receives its token."
            : kind === "key"
            ? (KEY_SOURCE[profile.provider] ?? "the provider's own console")
            : (LOCAL_SOURCE[profile.provider] ?? "this device"),
        connected: profile.connection_configured === true,
        // A llama.cpp profile's `model` is the *slot alias* the runtime serves
        // under (`local-gguf`), not a GGUF the owner chose — showing it as
        // "Selected: Local GGUF" claimed a choice nobody had made and no file
        // that existed. Which GGUF is actually serving is a deployment fact this
        // read does not carry, so the row says nothing rather than something
        // untrue.
        pinned:
          kind !== "gguf" && profile.model && profile.model !== "<model>" ? profile.model : "",
        running: profile.provider_running ?? null,
        ready: profile.ready === true,
      });
    }
    // On this machine first: it needs no account, so it is the cheapest answer to
    // the question the screen is asking.
    const order: Row["kind"][] = ["gguf", "detect", "endpoint", "subscription", "key"];
    return built.sort((left, right) => order.indexOf(left.kind) - order.indexOf(right.kind));
  });
  const isLocalKind = (kind: Row["kind"]) => kind === "gguf" || kind === "detect" || kind === "endpoint";
  const focusedRows = $derived(
    focus === "all" ? rows : rows.filter((row) => (focus === "local") === isLocalKind(row.kind)),
  );
  const shownRows = $derived.by<Row[]>(() => {
    const q = providerQuery.trim().toLowerCase();
    if (q === "") return focusedRows;
    return focusedRows.filter((row) =>
      [row.label, row.provider, row.source, CONNECTS[row.kind]].some((text) => text.toLowerCase().includes(q)),
    );
  });

  /** Per-row transient state, keyed by profile id. */
  let catalogue = $state<Record<string, ProviderModelList>>({});
  // Runtimes found on disk. An empty list alone cannot tell "stopped" from "absent".
  let onDisk = $state<Record<string, boolean>>({});
  let choice = $state<Record<string, string>>({});
  $effect(() => {
    const counts: Record<string, number> = {};
    for (const [profileId, list] of Object.entries(catalogue)) {
      counts[profileId] = list.status === "available" ? list.models.length : 0;
    }
    onselectable?.(counts);
  });
  let apiKey = $state<Record<string, string>>({});
  let keyShown = $state<Record<string, boolean>>({});
  let endpoint = $state<Record<string, string>>({});
  // An identity-linked key acts inside one workspace. Neither field
  // is offered up front: most keys need nothing here, and a box asking for a
  // "workspace ID" on first run is a question most owners cannot answer. The
  // provider's own refusal is what raises it, against the row that hit it.
  let workspaceId = $state<Record<string, string>>({});
  let wantsWorkspace = $state<Record<string, true>>({});
  let busy = $state<Record<string, "detecting" | "saving" | "pinning" | "deploying">>({});
  let note = $state<Record<string, string>>({});
  let failure = $state<Record<string, string>>({});
  let ggufModels = $state<Array<{ model_id: string; name: string; size_bytes: number }> | null>(null);
  let ggufError = $state<string | null>(null);
  /**
   * Credentials this screen stored or removed since it opened. A successful save
   * is proof a key exists, so the row switches to its model picker immediately
   * rather than waiting for the next `/api/models` snapshot to agree — which is
   * what left a just-connected provider still showing an empty key box.
   */
  let stored = $state<Record<string, boolean>>({});
  /** Which subscription plan the subscription client reports, so the row can name it rather than
      leaving an owner with several subscriptions guessing which is in use. */
  let subscriptionPlan = $state<string | null>(null);
  const isConnected = (row: Row) => stored[row.profileId] ?? row.connected;
  let loginPolling: ReturnType<typeof setTimeout> | null = null;

  function set<T>(map: Record<string, T>, key: string, value: T): Record<string, T> {
    return { ...map, [key]: value };
  }
  function drop<T>(map: Record<string, T>, key: string): Record<string, T> {
    return Object.fromEntries(Object.entries(map).filter(([id]) => id !== key));
  }

  const gigabytes = (value: number) => `${(value / 1024 ** 3).toFixed(1)} GB`;

  /** What the row calls itself. llama.cpp is named for what the owner has — GGUF
      files — rather than for the server that reads them. */
  const rowTitle = (row: Row) => (row.kind === "gguf" ? "Local GGUF" : row.label);

  /** Which runtimes are installed here. A failed look leaves the offer to install. */
  async function lookOnDisk() {
    try {
      const { runtimes } = await api.detectLocalRuntimes();
      onDisk = Object.fromEntries(runtimes.map((found) => [found.runtime, found.present]));
    } catch {
      onDisk = {};
    }
  }

  /** The provider's own catalogue, or an honest statement of why there is none. */
  async function detect(row: Row) {
    busy = set(busy, row.profileId, "detecting");
    failure = drop(failure, row.profileId);
    note = drop(note, row.profileId);
    try {
      const outcome = await listCatalogue(row.profileId);
      if (!outcome.ok) throw outcome;
      const answer = outcome.list;
      // A catalogue is keyed by model id in the dropdown, so a provider that
      // lists the same id twice would crash the render and freeze this row on
      // "Asking…". One id is one model: de-duplicate, keeping the provider's own
      // order. (This is the second half of the OpenRouter finding — the first
      // half was the redaction layer flattening three distinct ids into one.)
      const list = { ...answer, models: [...new Set(answer.models)] };
      if (row.provider === "ollama" && list.models.length === 0) await lookOnDisk();
      catalogue = set(catalogue, row.profileId, list);
      // A refusal can arrive as a 200 whose body says `unavailable` — the
      // provider answered, and what it said was no. The field has to be raised
      // from there too, not only from a thrown error.
      noteWorkspaceRefusalCode(row, list.reason_code);
      oncatalogue?.(
        row.profileId,
        list.status === "available" ? null : (list.reason_code ?? "provider_unavailable"),
      );
      if (list.status === "available" && list.models.length > 0) {
        // Pre-select the pinned model when the provider still serves it, so the
        // dropdown opens on the owner's own choice rather than on the provider's
        // first alphabetical one.
        choice = set(
          choice,
          row.profileId,
          list.models.includes(row.pinned) ? row.pinned : list.models[0],
        );
      }
    } catch (error) {
      // A bare reason code is not an answer. The same guidance the
      // key path already used says what happened and what to do about it, and
      // falls back to the code only when there is nothing better to say.
      const refusal = isRefusal(error) ? error : connectionRefusal(error);
      if (refusal.workspaceRefused) wantsWorkspace = set(wantsWorkspace, row.profileId, true);
      oncatalogue?.(row.profileId, refusal.reasonCode ?? "provider_unreachable");
      failure = set(
        failure,
        row.profileId,
        refusal.guidance
          ? `${refusal.guidance.message} ${refusal.guidance.fix}`
          : refusal.reasonCode
            ? `${row.label} could not be listed (${refusal.reasonCode}).`
            : `${row.label} could not be reached from this device.`,
      );
    } finally {
      busy = drop(busy, row.profileId);
    }
  }

  /** Raise the workspace field on the row the provider asked it of. */
  function noteWorkspaceRefusalCode(row: Row, reasonCode: string | null) {
    if (refusedForWorkspace(reasonCode)) wantsWorkspace = set(wantsWorkspace, row.profileId, true);
  }

  function isRefusal(value: unknown): value is ConnectionRefusal {
    return typeof value === "object" && value !== null && (value as { ok?: unknown }).ok === false;
  }

  /**
   * Add a workspace to a stored connection without re-pasting the key.
   *
   * A workspace on its own merges into the saved connection server-side, which
   * is the one shape that does: anything else replaces. So this sends nothing
   * but the workspace, and the catalogue read that follows is the proof it
   * worked.
   */
  async function addWorkspace(row: Row) {
    const value = (workspaceId[row.profileId] ?? "").trim();
    if (value === "") return;
    busy = set(busy, row.profileId, "saving");
    failure = drop(failure, row.profileId);
    try {
      const outcome = await saveWorkspace(row.profileId, value);
      if (!outcome.ok) {
        failure = set(
          failure,
          row.profileId,
          outcome.guidance
            ? `${outcome.guidance.message} ${outcome.guidance.fix}`
            : `${row.label} would not accept that workspace ID.`,
        );
        return;
      }
      wantsWorkspace = drop(wantsWorkspace, row.profileId);
      onchanged?.();
      await detect(row);
    } finally {
      busy = drop(busy, row.profileId);
    }
  }

  async function loadGguf() {
    ggufError = null;
    try {
      const library = await api.modelLibrary();
      ggufModels = library.models
        .filter((model) => model.complete)
        .map((model) => ({ model_id: model.model_id, name: model.name, size_bytes: model.size_bytes }));
    } catch {
      ggufModels = [];
      ggufError = "The local model library could not be read.";
    }
  }

  async function scanGguf() {
    ggufError = null;
    ggufModels = null;
    try {
      await api.rescanModelLibrary();
    } catch {
      ggufError = "Raiker could not scan the folders you approved.";
    }
    await loadGguf();
  }

  /** Store the key, then ask the provider what it serves. */
  async function saveKey(row: Row) {
    const key = (apiKey[row.profileId] ?? "").trim();
    if (key === "") return;
    busy = set(busy, row.profileId, "saving");
    failure = drop(failure, row.profileId);
    note = drop(note, row.profileId);
    try {
      const outcome = await saveConnection(row.profileId, {
        endpoint: endpoint[row.profileId] ?? "",
        apiKey: key,
      });
      if (!outcome.ok) throw outcome;
      // The value is gone from this page the moment it is stored; the row can
      // only ever report that a credential exists.
      apiKey = set(apiKey, row.profileId, "");
      stored = set(stored, row.profileId, true);
      note = set(note, row.profileId, `${row.label} credential stored. Reading its catalogue…`);
      onchanged?.();
      await detect(row);
      if (catalogue[row.profileId]?.status === "available") {
        const count = catalogue[row.profileId].models.length;
        note = set(
          note,
          row.profileId,
          catalogue[row.profileId].published
            ? `Key stored, not yet checked. Choose one of the ${count} models ${row.label} documents. The key is checked when that model is tested.`
            : `${row.label} answered with ${count} model${count === 1 ? "" : "s"}. Choose one.`,
        );
      } else {
        note = drop(note, row.profileId);
      }
    } catch (error) {
      const refusal = isRefusal(error) ? error : connectionRefusal(error);
      if (refusal.workspaceRefused) wantsWorkspace = set(wantsWorkspace, row.profileId, true);
      failure = set(
        failure,
        row.profileId,
        (refusal.guidance ? `${refusal.guidance.message} ${refusal.guidance.fix}` : null) ??
          (refusal.reasonCode
            ? `${row.label} refused the credential (${refusal.reasonCode}).`
            : `${row.label} would not accept that credential.`),
      );
    } finally {
      busy = drop(busy, row.profileId);
    }
  }

  /**
   * Whether the local subscription client is signed in to a subscription account that this
   * owner has *not* adopted. The row offers it; it never takes it.
   */
  let subscriptionAvailable = $state(false);

  /**
   * The model picker, on the first-run screen too.
   *
   * Setup offered one dropdown per provider and the Models page offered a
   * dialog with a search and a switch per model. The screen where an owner meets
   * a four-hundred-model catalogue for the *first* time was the one with the
   * weaker control, which is exactly backwards. It is the same component, so
   * both screens gain anything either one learns.
   */
  let pickerFor = $state<Row | null>(null);
  // Once per request: closing the picker must not reopen it.
  let openedPickerFor: string | null = null;
  $effect(() => {
    if (openPickerFor === null || openedPickerFor === openPickerFor) return;
    const row = rows.find((candidate) => candidate.profileId === openPickerFor);
    if (row === undefined || !isConnected(row) || (catalogue[row.profileId]?.models.length ?? 0) === 0) return;
    openedPickerFor = openPickerFor;
    pickerFor = row;
  });

  /**
   * Install a local runtime from here. Setup could detect Ollama and
   * LM Studio and, when neither was there, say so and stop — leaving an owner
   * on the one screen whose whole job is "choose where Raiker thinks" with
   * nothing to choose and nowhere to go. The download still comes from the
   * vendor and Raiker still accepts nobody's terms.
   */
  async function openInstaller(row: Row, runtime: "ollama" | "lmstudio") {
    busy = set(busy, row.profileId, "saving");
    failure = drop(failure, row.profileId);
    try {
      const plan = await api.previewModelOperation("install", runtime);
      const url = (plan as { source_url?: string }).source_url ?? "";
      if (!url.startsWith("https://")) throw new Error("unsafe source");
      window.open(url, "_blank", "noopener,noreferrer");
      note = set(
        note,
        row.profileId,
        `Opened the official ${row.label} download. Come back and press Detect once it is installed.`,
      );
    } catch {
      failure = set(failure, row.profileId, "The vendor's download page did not open. Nothing was installed. Allow pop-ups for Raiker, then choose the download again.");
    } finally {
      busy = drop(busy, row.profileId);
    }
  }

  /** True when this local runtime answered with nothing to offer. */
  function needsInstall(row: Row): boolean {
    if (row.provider !== "ollama" && row.provider !== "lm-studio") return false;
    if (onDisk[row.provider]) return false;
    const list = catalogue[row.profileId];
    return list !== undefined && list.models.length === 0;
  }

  async function readSubscriptionStatus(row: Row, poll = false) {
    try {
      const status = await api.codexSubscriptionStatus();
      const connected = status.connection_status === "connected";
      stored = set(stored, row.profileId, connected);
      subscriptionAvailable = status.connection_status === "available";
      subscriptionPlan = status.plan_type;
      if (connected) {
        note = set(note, row.profileId, "Reading available models…");
        await detect(row);
      } else if (status.connection_status === "codex_missing") {
        failure = set(failure, row.profileId, "Codex is not installed on this device.");
      } else if (subscriptionAvailable && poll) {
        // The owner pressed "Sign in with the subscription service" and has now finished it in
        // the browser, so adopting the account is what they asked for. Nothing
        // adopts on a plain read — that is the whole point.
        await connectSubscription(row);
      } else if (poll) {
        note = set(note, row.profileId, "Finish sign-in in the browser. Raiker will check again shortly.");
        loginPolling = setTimeout(() => void readSubscriptionStatus(row, true), 2000);
      }
    } catch {
      failure = set(failure, row.profileId, "The local Codex client could not report ChatGPT sign-in status.");
    }
  }

  /** Adopt the account the subscription client is already signed in to — the owner's explicit act. */
  async function connectSubscription(row: Row) {
    busy = set(busy, row.profileId, "saving");
    failure = drop(failure, row.profileId);
    try {
      const status = await api.connectCodexSubscription();
      stored = set(stored, row.profileId, true);
      subscriptionAvailable = false;
      subscriptionPlan = status.plan_type;
      note = set(note, row.profileId, "Reading available models…");
      busy = drop(busy, row.profileId);
      await detect(row);
    } catch {
      busy = drop(busy, row.profileId);
      failure = set(failure, row.profileId, "That subscription could not be connected.");
    }
  }

  /** Forget the subscription here; the subscription client keeps its own session. */
  async function disconnectSubscription(row: Row) {
    busy = set(busy, row.profileId, "saving");
    failure = drop(failure, row.profileId);
    note = drop(note, row.profileId);
    try {
      await api.disconnectCodexSubscription();
      stored = set(stored, row.profileId, false);
      subscriptionPlan = null;
      catalogue = drop(catalogue, row.profileId);
      onchanged?.();
    } catch {
      failure = set(failure, row.profileId, "The ChatGPT subscription could not be disconnected.");
    } finally {
      busy = drop(busy, row.profileId);
    }
  }

  /** The owner's own sign-in finished and the account is adopted. */
  let switchingAccount = $state(false);
  async function subscriptionConnected(row: Row, plan: string | null) {
    switchingAccount = false;
    stored = set(stored, row.profileId, true);
    subscriptionAvailable = false;
    subscriptionPlan = plan;
    failure = drop(failure, row.profileId);
    note = set(note, row.profileId, "Reading available models…");
    await detect(row);
  }

  /** Point the chat-completions profile at the owner's own server, then ask it. */
  async function saveEndpoint(row: Row) {
    const url = (endpoint[row.profileId] ?? "").trim();
    if (url === "") return;
    busy = set(busy, row.profileId, "saving");
    failure = drop(failure, row.profileId);
    note = drop(note, row.profileId);
    try {
      const outcome = await saveConnection(row.profileId, { endpoint: url });
      if (!outcome.ok) {
        failure = set(
          failure,
          row.profileId,
          (outcome.guidance ? `${outcome.guidance.message} ${outcome.guidance.fix}` : null) ??
            (outcome.reasonCode
              ? `That endpoint was refused (${outcome.reasonCode}).`
              : "That endpoint was refused."),
        );
        return;
      }
      note = set(note, row.profileId, "Endpoint saved. Asking it what it serves…");
      onchanged?.();
      await detect(row);
      if (catalogue[row.profileId]?.status === "available") note = drop(note, row.profileId);
    } finally {
      busy = drop(busy, row.profileId);
    }
  }

  async function forget(row: Row) {
    if (
      !(await askConfirm({
        title: `Remove the stored ${row.label} credential from this Raiker instance?`,
        body: `Nothing at ${row.label} is changed.`,
        confirmLabel: "Remove credential",
        danger: true,
      }))
    )
      return;
    busy = set(busy, row.profileId, "saving");
    try {
      if (!(await removeConnection(row.profileId)).ok) {
        failure = set(failure, row.profileId, `The ${row.label} credential could not be removed.`);
        return;
      }
      catalogue = drop(catalogue, row.profileId);
      choice = drop(choice, row.profileId);
      stored = set(stored, row.profileId, false);
      note = set(note, row.profileId, `${row.label} credential removed.`);
      onchanged?.();
    } finally {
      busy = drop(busy, row.profileId);
    }
  }

  /**
   * Pin one concrete model to this profile. Enforced gate-manager-only
   * server-side. The model is named by the caller now rather than read out of a
   * dropdown, because there is no dropdown any more.
   */
  async function pin(row: Row, chosenModel: string) {
    const model = chosenModel.trim();
    if (model === "") return;
    busy = set(busy, row.profileId, "pinning");
    failure = drop(failure, row.profileId);
    try {
      await api.selectModel(row.profileId, model);
      // The row's own "Selected: …" line already names it, and saying the same
      // model twice in two sentences is the kind of text this screen has least
      // room for.
      note = drop(note, row.profileId);
      onchanged?.();
      onselected?.(row.profileId, model);
      // Use is the choice: the picker has done its job once the default is set.
      if (pickerFor?.profileId === row.profileId) pickerFor = null;
    } catch (error) {
      failure = set(
        failure,
        row.profileId,
        describeFailure("That model was not chosen", "Turns keep the previous model.", "Try again.", error),
      );
    } finally {
      busy = drop(busy, row.profileId);
    }
  }

  /** Start serving one local GGUF. The runtime, not this page, picks the slot. */
  async function deploy(row: Row) {
    const modelId = (choice[row.profileId] ?? "").trim();
    if (modelId === "") return;
    busy = set(busy, row.profileId, "deploying");
    failure = drop(failure, row.profileId);
    try {
      await api.deployLocalModel(modelId);
      note = set(
        note,
        row.profileId,
        "Deployment queued. llama.cpp decides which of its four slots serves this model, and that slot becomes the selected profile once it answers — follow it in Activity.",
      );
      onchanged?.();
    } catch {
      failure = set(
        failure,
        row.profileId,
        "That model could not be deployed. It needs `llama-server` on PATH and a complete GGUF.",
      );
    } finally {
      busy = drop(busy, row.profileId);
    }
  }



  /** What a listing attempt actually found, in the row's own words. */
  function catalogueNote(row: Row, list: ProviderModelList): string {
    switch (list.status) {
      case "available":
        return list.models.length === 0
          ? `${row.label} answered, and is serving no models yet.`
          : list.published
            ? `${list.models.length} models named in ${row.label}'s documentation.`
            : `${list.models.length} model${list.models.length === 1 ? "" : "s"} from ${row.label}.`;
      case "policy_denied": {
        // A refused address or a connection bound elsewhere has its
        // own repair; only an unexplained denial is the gate.
        const denied = providerErrorGuidance(list.reason_code);
        if (denied !== null) return `${row.label}: ${denied.message} ${denied.fix}`;
        return `${row.label} is blocked by provider policy. Enable its gate in Permissions first.`;
      }
      case "unsupported":
        return `${row.label} does not publish a model list. Type the exact model id instead.`;
      default:
        // "could not be reached" was said about every failure,
        // including a provider that answered perfectly well and rejected the
        // key. Sending the owner to check their network for a credential
        // problem is a wrong instruction, not a vague one, so each cause now
        // names the thing to fix.
        if (row.kind === "endpoint") {
          // An endpoint may be another machine: name the address that did not
          // answer rather than claiming something about this device.
          const url = (endpoint[row.profileId] ?? "").trim();
          return url === ""
            ? `${row.label} did not answer. Save the server's address, then Detect.`
            : `Nothing answered at ${url}. Check that the server is running and the address is right.`;
        }
        if (row.kind !== "key") return `${row.label} is not running on this device.`;
        // A governed reason code carries the provider's own detail after a
        // colon (`provider_auth_failed:http_401`), so the family is the prefix.
        // Matching the whole string would silently fall through to the network
        // sentence, which is the exact wrong instruction this fixes.
        return keyFailureNote(row, list.reason_code);
    }
  }

  /** Why a stored key produced no catalogue, named so the fix is obvious. */
  function keyFailureNote(row: Row, reasonCode: string | null): string {
    const cause = (reasonCode ?? "").split(":")[0];
    if (cause === "provider_auth_failed") {
      return `${row.label} rejected this key. Check it, or paste a new one.`;
    }
    if (cause === "provider_rate_limited") {
      return `${row.label} is rate-limiting this key right now. Try again shortly.`;
    }
    if (cause === "provider_quota_exhausted") {
      return `${row.label} says this account is out of quota.`;
    }
    if (cause === "provider_timeout") {
      return `${row.label} did not answer in time. Try again.`;
    }
    // Found on first run while proving the workspace field. A refusal
    // the *server already classified* arrived here as a 200 whose body says
    // `unavailable`, not as a thrown error, so the four causes above were the
    // whole list and everything else fell through to "check your network" — the
    // earlier defect, alive on the one screen where an owner meets
    // it first. The shared guidance is the same table Models uses, so a code
    // either surface learns is known to both.
    const guidance = providerErrorGuidance(reasonCode);
    if (guidance !== null) return `${row.label}: ${guidance.message} ${guidance.fix}`;
    // The same last-resort sentence Models uses, from the same
    // helper. This branch is only reached for `row.kind === "key"`, so the
    // destination is always off-machine here; a local runtime took the "is not
    // running on this device" branch above.
    return unreachableProviderNote(row.label, true);
  }

  // Local runtimes are asked once on open: detection is the row's whole content,
  // and a row that waits for a click to say what it found is a row that reads as
  // empty. Hosted providers are asked only when a credential is already stored —
  // there is nothing to ask with otherwise.
  let probed = false;
  $effect(() => {
    if (probed || rows.length === 0) return;
    probed = true;
    void loadGguf();
    for (const row of rows) {
      if (row.kind === "detect" || (row.kind === "key" && isConnected(row))) void detect(row);
      if (row.kind === "subscription") void readSubscriptionStatus(row);
    }
  });

  onDestroy(() => {
    if (loginPolling !== null) clearTimeout(loginPolling);
  });
</script>

<div class="provider-matrix">
  {#if focusedRows.length > 6}
    <div class="provider-filter">
      <label class="sr-only" for="provider-filter-input">Find a provider</label>
      <input id="provider-filter-input" type="search" placeholder="Find a provider — Ollama, OpenAI, Anthropic…"
        bind:value={providerQuery} autocomplete="off" data-testid="provider-filter"
        onkeydown={(event) => { if (event.key === "Escape" && providerQuery !== "") { event.stopPropagation(); providerQuery = ""; } }} />
      <span class="sr-only" role="status" aria-live="polite">
        {providerQuery.trim() === "" ? "" : `${shownRows.length} ${shownRows.length === 1 ? "provider" : "providers"} match`}
      </span>
    </div>
    {#if shownRows.length === 0}
      <p class="note" data-testid="provider-filter-empty">No provider matches “{providerQuery.trim()}”. Any server that speaks the OpenAI API can be added under <strong>OpenAI-compatible</strong>.</p>
    {/if}
  {/if}
  {#if groupHas("local")}
  <div class="group-head">
    <h3>On this machine</h3>
    <p>No account and no network. Raiker asks each local model server what it is serving.</p>
  </div>
  {/if}

  {#each shownRows.filter((row) => row.kind === "gguf" || row.kind === "detect" || row.kind === "endpoint") as row (row.profileId)}
    <div class="row" role="group" aria-label={rowTitle(row)} data-provider={row.provider}>
      <div class="identity">
        <ProviderLogo provider={row.provider} />
        <div>
          <strong>{rowTitle(row)}</strong><span class="connects">{CONNECTS[row.kind]}</span>
          <small>{row.source}</small>
        </div>
      </div>

      <div class="controls">
        {#if row.kind === "gguf"}
          <label class="field">
            <span class="sr-only">GGUF model to serve</span>
            <select
              class="select"
              aria-label="GGUF model to serve"
              bind:value={choice[row.profileId]}
              disabled={ggufModels === null || ggufModels.length === 0}
            >
              {#if ggufModels === null}
                <option value="">Reading your approved folders…</option>
              {:else if ggufModels.length === 0}
                <option value="">No complete GGUF found</option>
              {:else}
                {#each ggufModels as model (model.model_id)}
                  <option value={model.model_id}>{model.name} · {gigabytes(model.size_bytes)}</option>
                {/each}
              {/if}
            </select>
          </label>
          <button class="btn btn-ghost btn-sm" type="button" onclick={() => void scanGguf()}>
            <Icon name="refresh" size="sm" /> Scan
          </button>
          <button
            class="btn btn-sm btn-primary"
            type="button"
            disabled={busy[row.profileId] !== undefined || !(choice[row.profileId] ?? "")}
            onclick={() => void deploy(row)}
          >
            {busy[row.profileId] === "deploying" ? "Starting…" : "Serve this model"}
          </button>
        {:else}
          {#if row.kind === "endpoint"}
            <!-- A chat-completions server is the one local row whose *address*
                 the owner owns. Without this the row said "any server you run" and
                 could only ever reach the profile's default port, which is a
                 promise it could not keep. Saving the endpoint goes through the
                 same governed connection path a key does, so the endpoint policy
                 (loopback vs private network vs remote) is classified server-side
                 exactly as it is everywhere else. -->
            <label class="field key-field">
              <span class="sr-only">{row.label} endpoint</span>
              <!-- The browser will otherwise offer the credential the owner
                   just typed into Raiker's own sign-in form, and drop their
                   username into a provider address. -->
              <input
                class="input"
                type="url"
                spellcheck="false"
                autocomplete="off"
                placeholder="http://127.0.0.1:8000/v1"
                aria-label={`${row.label} endpoint`}
                bind:value={endpoint[row.profileId]}
              />
            </label>
            <button
              class="btn btn-ghost btn-sm"
              type="button"
              disabled={busy[row.profileId] !== undefined || !(endpoint[row.profileId] ?? "").trim()}
              onclick={() => void saveEndpoint(row)}
            >
              {busy[row.profileId] === "saving" ? "Saving…" : "Save endpoint"}
            </button>
          {/if}
          <!-- No dropdown. Choosing which models are kept and choosing
               which one answers were two controls over the same list, and one of
               them was a `<select>` of four hundred entries with no search. Both
               questions are asked in the picker now, which has one. -->
          {#if busy[row.profileId] === "detecting"}
            <span class="row-note" role="status">Asking {row.label}…</span>
          {/if}
          <button
            class="btn btn-ghost btn-sm"
            type="button"
            disabled={busy[row.profileId] !== undefined}
            onclick={() => void detect(row)}
          >
            <Icon name="refresh" size="sm" /> Detect
          </button>
          {#if needsInstall(row)}
            <!-- A runtime that is not installed is the one case where
                 "Detect" can never help. The download is the vendor's own. -->
            <button
              class="btn btn-sm btn-primary"
              type="button"
              disabled={busy[row.profileId] !== undefined}
              onclick={() => void openInstaller(row, row.provider === "ollama" ? "ollama" : "lmstudio")}
            >
              {busy[row.profileId] === "saving" ? "Opening…" : `Install ${row.label}`}
            </button>
          {:else if (catalogue[row.profileId]?.models.length ?? 0) > 0}
            <button class="btn btn-sm btn-primary" type="button" onclick={() => (pickerFor = row)}>
              {row.pinned ? "Change model" : "Choose a model"}
            </button>
          {/if}
        {/if}
      </div>

      <p class="state">
        <!-- Owner decision, 2026-10-04 — a running service is said to be
             running before anything is chosen from it, and a chosen model says
             whether its check passed. Raiker re-checks both on its own. -->
        {#if row.running === true}<span class="running" data-testid="service-running">Running on this device</span>{/if}
        {#if row.pinned}<span class="pinned">Selected: {modelName(row.pinned)}</span>{#if row.ready}<span class="ready">Ready</span>{/if}{/if}
        {#if failure[row.profileId]}<span class="failed" role="alert">{failure[row.profileId]}</span>
        {:else if note[row.profileId]}<span role="status">{note[row.profileId]}</span>
        {:else if row.kind === "gguf" && ggufError}<span class="failed" role="alert">{ggufError}</span>
        {:else if catalogue[row.profileId]}<span>{catalogueNote(row, catalogue[row.profileId])}</span>{/if}
      </p>
    </div>
  {/each}

  {#if groupHas("subscription")}
  <div class="group-head">
    <h3>With your ChatGPT subscription</h3>
    <p>Sign in through the local Codex client. Raiker never asks for or stores your ChatGPT token.</p>
  </div>
  {/if}

  {#each shownRows.filter((row) => row.kind === "subscription") as row (row.profileId)}
    <div class="row" role="group" aria-label={rowTitle(row)} data-provider={row.provider}>
      <div class="identity">
        <ProviderLogo provider={row.provider} />
        <div><strong>{rowTitle(row)}</strong><span class="connects">{CONNECTS[row.kind]}</span><small>{row.source}</small></div>
      </div>
      <div class="controls">
        {#if isConnected(row)}
          <span class="badge tone-ok">
            <Icon name="lock" size="sm" />
            {subscriptionPlan
              ? `${subscriptionPlan.charAt(0).toUpperCase()}${subscriptionPlan.slice(1)} connected`
              : "Connected"}
          </span>
          <button class="btn btn-ghost btn-sm icon-only" type="button" disabled={busy[row.profileId] !== undefined} onclick={() => void detect(row)} aria-label="Refresh" title="Refresh"><Icon name="refresh" size="sm" /></button>
          {#if (catalogue[row.profileId]?.models.length ?? 0) > 0}
            <button class="btn btn-sm btn-primary" type="button" onclick={() => (pickerFor = row)}>{row.pinned ? "Change model" : "Choose a model"}</button>
          {/if}
          <!-- Reachable while connected: an owner holding more than one subscription service
               plan has no other way to move Raiker between them. -->
          <button class="btn btn-ghost btn-sm" type="button" aria-expanded={switchingAccount} disabled={busy[row.profileId] !== undefined} onclick={() => (switchingAccount = !switchingAccount)}>Switch account</button>
          <button class="btn btn-ghost btn-sm" type="button" disabled={busy[row.profileId] !== undefined} onclick={() => void disconnectSubscription(row)}>Sign out</button>
          {#if switchingAccount}
            <SubscriptionSignIn label="Sign in to another account" onconnected={(plan) => void subscriptionConnected(row, plan)} />
          {/if}
        {:else if subscriptionAvailable}
          <!-- The subscription client is signed in to somebody's subscription account. That
               is an offer, not a connection: a fresh Raiker on a shared machine
               must not adopt an account nobody here chose. -->
          <button class="btn btn-sm btn-primary" type="button" disabled={busy[row.profileId] !== undefined} onclick={() => void connectSubscription(row)}>{busy[row.profileId] === "saving" ? "Connecting…" : "Use this subscription"}</button>
          <button class="btn btn-ghost btn-sm" type="button" aria-expanded={switchingAccount} disabled={busy[row.profileId] !== undefined} onclick={() => (switchingAccount = !switchingAccount)}>Use a different account</button>
          {#if switchingAccount}
            <SubscriptionSignIn label="Sign in to another account" onconnected={(plan) => void subscriptionConnected(row, plan)} />
          {/if}
        {:else}
          <!-- Install, browser sign-in, device code and adoption
               in one control shared with the Models page. -->
          <SubscriptionSignIn onconnected={(plan) => void subscriptionConnected(row, plan)} />
          <button class="btn btn-ghost btn-sm" type="button" disabled={busy[row.profileId] !== undefined} onclick={() => void connectSubscription(row)}>Use existing sign-in</button>
        {/if}
      </div>
      <p class="state">
        {#if row.pinned}<span class="pinned">Selected: {modelName(row.pinned)}</span>{/if}
        {#if failure[row.profileId]}<span class="failed" role="alert">{failure[row.profileId]}</span>
        {:else if note[row.profileId]}<span role="status">{note[row.profileId]}</span>
        {:else if catalogue[row.profileId]}<span>{catalogueNote(row, catalogue[row.profileId])}</span>
        {:else if subscriptionAvailable}<span>{subscriptionPlan ? `A ${subscriptionPlan} account is signed in to Codex on this device.` : "A ChatGPT account is signed in to Codex on this device."} Raiker will not use it until you say so.</span>
        {:else if !isConnected(row)}<span>Sign in with the ChatGPT subscription on this device.</span>{/if}
      </p>
    </div>
  {/each}

  {#if groupHas("key")}
  <div class="group-head">
    <h3>With an API key</h3>
    <p>
      Paste a key and Raiker asks that provider for its own catalogue. The key is
      encrypted at rest and never shown again — this page can only report that one
      is stored.
    </p>
  </div>
  {/if}

  {#if focus === "account" && providerQuery.trim() === ""}
    {@const waiting = shownRows.filter((row) => row.kind === "key" && !isConnected(row) && openKey !== row.profileId)}
    {@const popular = waiting.filter((row) => POPULAR_PROVIDERS.includes(row.provider)).sort((a, b) => POPULAR_PROVIDERS.indexOf(a.provider) - POPULAR_PROVIDERS.indexOf(b.provider))}
    {@const others = waiting.filter((row) => !POPULAR_PROVIDERS.includes(row.provider))}
    <div class="tiles" aria-label="Providers">
      {#each [...popular, ...(moreProviders ? others : [])] as row (row.profileId)}
        <button type="button" class="tile" aria-label={`Connect ${rowTitle(row)}`} onclick={() => (openKey = row.profileId)}>
          <ProviderLogo provider={row.provider} />
          <span>{rowTitle(row)}</span>
        </button>
      {/each}
      {#if !moreProviders && others.length > 0}
        <button type="button" class="tile more" onclick={() => (moreProviders = true)}>
          <span>{others.length} more providers</span>
        </button>
      {/if}
    </div>
  {/if}

  {#each shownRows.filter((row) => row.kind === "key" && (focus !== "account" || providerQuery.trim() !== "" || isConnected(row) || openKey === row.profileId)) as row (row.profileId)}
    <div class="row" role="group" aria-label={rowTitle(row)} data-provider={row.provider}>
      <div class="identity">
        <ProviderLogo provider={row.provider} />
        <div>
          <strong>{rowTitle(row)}</strong><span class="connects">{CONNECTS[row.kind]}</span>
          <small>{row.source}</small>
        </div>
      </div>

      <div class="controls">
        {#if isConnected(row)}
          <span class="badge tone-ok"><Icon name="lock" size="sm" /> Key stored</span>
          {#if busy[row.profileId] === "detecting"}
            <span class="row-note" role="status">Asking {row.label}…</span>
          {:else if (catalogue[row.profileId]?.models.length ?? 0) > 0}
            <button class="btn btn-sm btn-primary" type="button" onclick={() => (pickerFor = row)}>
              {row.pinned ? "Change model" : "Choose a model"}
            </button>
          {/if}
          <button
            class="btn btn-ghost btn-sm"
            type="button"
            disabled={busy[row.profileId] !== undefined}
            onclick={() => void forget(row)}
          >
            Forget key
          </button>
        {:else}
          <label class="field key-field">
            <span class="sr-only">{row.label} API key</span>
            <input
              class="input"
              type={keyShown[row.profileId] ? "text" : "password"}
              autocomplete="new-password"
              autocapitalize="off"
              spellcheck="false"
              placeholder={`${row.label} API key`}
              aria-label={`${row.label} API key`}
              bind:value={apiKey[row.profileId]}
              onkeydown={(event) => {
                if (event.key === "Enter") {
                  event.preventDefault();
                  void saveKey(row);
                }
              }}
            />
          </label>
          <button
            class="btn btn-ghost btn-sm"
            type="button"
            aria-label={`${keyShown[row.profileId] ? "Hide" : "Show"} ${row.label} key`}
            onclick={() => (keyShown = { ...keyShown, [row.profileId]: !keyShown[row.profileId] })}
          >{keyShown[row.profileId] ? "Hide" : "Show"}</button>
          <button
            class="btn btn-sm btn-primary"
            type="button"
            disabled={busy[row.profileId] !== undefined || !(apiKey[row.profileId] ?? "").trim()}
            onclick={() => void saveKey(row)}
          >
            {busy[row.profileId] === "saving" ? "Saving…" : "Save and list models"}
          </button>
          {@const page = brand(row.provider)}
          {#if page.loginUrl}
            <a class="key-link" href={page.loginUrl} target="_blank" rel="noopener noreferrer"
              >{page.loginLabel}<span class="sr-only"> (opens in your browser)</span></a
            >
          {/if}
        {/if}
      </div>

      <!-- Raised by the provider's refusal, not offered up front. -->
      {#if wantsWorkspace[row.profileId]}
        <div class="workspace-row">
          <label class="field key-field">
            <span class="sr-only">{row.label} workspace ID</span>
            <input
              class="input"
              type="text"
              spellcheck="false"
              autocapitalize="off"
              autocomplete="off"
              placeholder="Workspace ID"
              aria-label={`${row.label} workspace ID`}
              bind:value={workspaceId[row.profileId]}
              onkeydown={(event) => {
                if (event.key === "Enter") {
                  event.preventDefault();
                  void addWorkspace(row);
                }
              }}
            />
          </label>
          <button
            class="btn btn-sm btn-primary"
            type="button"
            disabled={busy[row.profileId] !== undefined ||
              !(workspaceId[row.profileId] ?? "").trim()}
            onclick={() => void addWorkspace(row)}
          >
            {busy[row.profileId] === "saving" ? "Saving…" : "Add workspace"}
          </button>
        </div>
      {/if}

      <p class="state">
        {#if row.pinned}<span class="pinned">Selected: {modelName(row.pinned)}</span>{/if}
        {#if failure[row.profileId]}<span class="failed" role="alert">{failure[row.profileId]}</span>
        {:else if note[row.profileId]}<span role="status">{note[row.profileId]}</span>
        {:else if catalogue[row.profileId]}<span>{catalogueNote(row, catalogue[row.profileId])}</span>
        {:else if !isConnected(row)}<span>Key from {row.source}.</span>{/if}
        {#if !isConnected(row) && providerNote(row.provider)}<span>{providerNote(row.provider)}</span>{/if}
      </p>
    </div>
  {/each}
</div>

{#if pickerFor !== null}
  <!-- The same picker the Models page opens, on the screen where an
       owner meets a catalogue for the first time. Its search and its per-model
       switches are the component's, not a second copy of them. -->
  {@const picked = pickerFor}
  <!-- Modal, not `open`: a transformed ancestor on the setup screen turned
       `position: fixed` into "fixed to that ancestor", so the picker opened in
       the middle of a long page, often off screen. The top layer ignores it. -->
  <dialog
    class="picker-dialog modal-card"
    out:leaveDialog
    aria-labelledby="matrix-picker-title"
    {@attach (node: HTMLDialogElement) => {
      if (node.open) return;
      if (typeof node.showModal === "function") node.showModal();
      else node.setAttribute("open", "");
    }}
    onclose={() => (pickerFor = null)}
    onclick={(event) => { if (event.target === event.currentTarget) pickerFor = null; }}
  >
    <header>
      <ProviderLogo provider={picked.provider} size={26} />
      <h2 id="matrix-picker-title">{picked.label} models</h2>
      <button type="button" class="close" aria-label="Close model picker" onclick={() => (pickerFor = null)}><Icon name="x" size="sm" /></button>
    </header>
    <AvailableModels
      provider={picked.provider}
      profileId={picked.profileId}
      catalogue={catalogue[picked.profileId]?.models ?? []}
      chosen={availableFor(picked.profileId)}
      defaultModel={picked.pinned}
      onuse={(model) => void pin(picked, model)}
      onsaved={() => onchanged?.()}
    />
    <footer>
      <button type="button" class="btn btn-ghost btn-sm" onclick={() => (pickerFor = null)}>Done</button>
    </footer>
  </dialog>
{/if}

<style>
  .picker-dialog {
    position: fixed;
    inset: 0;
    z-index: var(--z-scrim);
    width: min(28rem, calc(100vw - 2rem));
    max-height: min(80vh, 34rem);
    margin: auto;
    display: grid;
    grid-template-rows: auto minmax(0, 1fr) auto;
    gap: var(--space-3);
    padding: var(--space-4);
    border: 1px solid var(--border);
    border-radius: var(--r-lg);
    background: var(--surface);
    color: var(--text-1);
    box-shadow: var(--shadow-2);
  }
  .picker-dialog::backdrop { background: var(--overlay); }
  .picker-dialog header { display: flex; align-items: center; gap: var(--space-2); }
  .picker-dialog h2 { margin: 0; font-size: var(--text-base); }
  .picker-dialog .close {
    margin-left: auto;
    border: 0; background: transparent; color: var(--text-3);
    font-size: var(--text-xl); line-height: 1; cursor: pointer; padding: 0.1rem 0.35rem;
  }
  @media (max-width: 767px), (pointer: coarse) {
    .picker-dialog .close { min-width: 44px; min-height: 44px; }
  }
  .picker-dialog footer { display: flex; justify-content: flex-end; }

  .provider-matrix {
    display: grid;
    gap: var(--space-2);
    min-width: 0;
  }
  .tiles {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(9.5rem, 1fr));
    gap: 0.5rem;
    margin-bottom: 0.5rem;
  }
  .tile {
    display: flex;
    align-items: center;
    gap: 0.55rem;
    min-height: 3rem;
    padding: 0.5rem 0.75rem;
    border: 1px solid var(--border);
    border-radius: var(--r-md);
    background: var(--surface);
    color: var(--text-1);
    font: inherit;
    font-size: var(--text-sm);
    font-weight: 500;
    text-align: left;
    cursor: pointer;
  }
  .tile:hover { border-color: var(--accent-border); }
  .tile.more { justify-content: center; color: var(--accent); font-weight: 500; }
  .group-head {
    margin-top: var(--space-2);
  }
  .group-head:first-child {
    margin-top: 0;
  }
  .group-head h3 {
    margin: 0;
  }
  .group-head p {
    margin: 0.15rem 0 0;
    max-width: 62ch;
    color: var(--text-2);
    font-size: var(--text-sm);
    line-height: 1.45;
  }
  /* One row is one provider: who it is, how to reach it, and what it found. The
     three parts keep their own column on a wide screen and stack in order on a
     narrow one, so the row never becomes a grid the eye has to reassemble. */
  .row {
    display: grid;
    grid-template-columns: minmax(11rem, 15rem) minmax(0, 1fr);
    align-items: center;
    gap: var(--space-2) var(--space-3);
    padding: var(--space-3);
    border: 1px solid var(--border);
    border-radius: var(--r-md);
    background: var(--surface);
  }
  .identity {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    min-width: 0;
  }
  .identity strong {
    display: block;
    color: var(--text-1);
    font-size: var(--text-md);
  }
  .identity small {
    display: block;
    color: var(--text-3);
    font-size: var(--text-2xs);
    line-height: 1.35;
  }
  .controls {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    flex-wrap: wrap;
    justify-content: flex-end;
    min-width: 0;
  }
  @media (max-width: 40rem) {
    .row { grid-template-columns: minmax(0, 1fr); }
    .controls { justify-content: flex-start; }
  }
  /* An open subscription sign-in gets the row's full line. */
  .controls :global([data-expanded="true"]) { flex: 1 1 100%; }
  .field {
    display: block;
    min-width: 0;
    flex: 1 1 11rem;
  }
  .field .select,
  .field .input {
    width: 100%;
  }
  .key-field {
    flex: 1 1 15rem;
  }
  /* Where the key comes from, on its own line under the field it fills. */
  .key-link {
    flex: 1 0 100%;
    font-size: var(--text-sm);
  }
  /* The same shape as the key row it follows, so a row that gains
     this field does not change layout beyond one extra line. It wraps rather
     than shrinking the input on a narrow window. */
  .workspace-row {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.5rem;
    margin-top: 0.5rem;
    min-width: 0;
  }
  .state {
    grid-column: 1 / -1;
    display: flex;
    flex-wrap: wrap;
    gap: 0.25rem var(--space-2);
    margin: 0;
    color: var(--text-3);
    font-size: var(--text-xs);
    line-height: 1.4;
  }
  .pinned {
    color: var(--accent);
    font-weight: 500;
  }
  .failed {
    color: var(--danger);
  }
  .running,
  .ready {
    color: var(--ok);
    font-weight: 500;
  }
  .provider-filter { margin-bottom: 0.75rem; }
  .provider-filter input { width: 100%; }
  .connects { font-size: var(--text-xs); color: var(--text-3); margin-left: 0.4rem; white-space: nowrap; }
</style>
