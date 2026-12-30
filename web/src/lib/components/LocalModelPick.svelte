<!--
  One named local model for this machine: what it is, what it costs in disk and
  memory, and one button that gets it, tests it and makes it the default.

  Nothing is downloaded until the button is pressed. The download is the same
  durable Ollama pull that Activity lists, so it survives leaving this screen;
  coming back finds it and carries on. The model becomes the default only after
  it has answered a test request.
-->
<script lang="ts">
  import { onDestroy, onMount } from "svelte";
  import { api } from "../api";
  import type { ModelOperation } from "../apiTypes";
  import { failure } from "../errorCopy";
  import type { LocalPickView } from "../generated/apiContract";
  import { onReturnToApp } from "../returnAndDetect";
  import { openRuntimeInstaller } from "../runtimeInstall";
  import ProviderLogo from "./ProviderLogo.svelte";

  let {
    onready,
    onalternative,
  }: {
    /** The model answered its test and is now the default. */
    onready?: (profileId: string, model: string) => void | Promise<void>;
    /** Open the other way to get a local model. Without it, a link does. */
    onalternative?: () => void;
  } = $props();

  let view = $state<LocalPickView | null>(null);
  let readError = $state("");
  let step = $state<"idle" | "starting" | "downloading" | "testing" | "done">("idle");
  let operation = $state<ModelOperation | null>(null);
  let cancelling = $state(false);
  let notice = $state("");
  let error = $state("");
  /** The model being tested or in use, which may be an installed equivalent. */
  let using = $state("");
  let alive = true;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let cancelReturn: (() => void) | null = null;

  const POLL_MS = 2_000;
  const ENDED = ["complete", "failed", "cancelled"];
  // Decimal, as the model library states sizes; memory is stated as fitted.
  const gigabytes = (bytes: number) => `${(bytes / 1e9).toFixed(1)} GB`;

  const pick = $derived(view?.pick ?? null);
  const source = $derived(pick ? pick.source.replace(/^https:\/\//, "").split("/")[0] : "");

  async function read(): Promise<void> {
    readError = "";
    try {
      const answer = await api.localModelPick();
      if (alive) view = answer;
    } catch (e) {
      if (alive) readError = failure("The recommended model could not be read", "Nothing was downloaded.", "Choose Check again.", e);
    }
  }

  async function activePull(): Promise<ModelOperation | undefined> {
    const items = (await api.modelOperations()).items ?? [];
    return items.find((item) => item.kind === "pull" && item.target === pick?.model && !ENDED.includes(item.state));
  }

  onMount(() => {
    void (async () => {
      await read();
      if (!alive || pick === null) return;
      // A pull already running for this model is followed, never started twice.
      const running = await activePull().catch(() => undefined);
      if (alive && running && step === "idle") {
        operation = running;
        step = "downloading";
        void follow(running.operation_id);
      }
    })();
  });
  onDestroy(() => {
    alive = false;
    clearTimeout(timer);
    cancelReturn?.();
  });

  async function follow(id: string): Promise<void> {
    clearTimeout(timer);
    let item: ModelOperation | undefined;
    try {
      item = (await api.modelOperations()).items.find((candidate) => candidate.operation_id === id);
    } catch {
      // One failed read is not a failed download.
      if (alive) timer = setTimeout(() => void follow(id), POLL_MS);
      return;
    }
    // A cancel and the timer can both be reading; the first to see the end acts.
    if (!alive || step !== "downloading") return;
    if (item !== undefined && !ENDED.includes(item.state)) {
      operation = item;
      clearTimeout(timer);
      timer = setTimeout(() => void follow(id), POLL_MS);
      return;
    }
    operation = null;
    cancelling = false;
    step = "idle";
    if (item === undefined) {
      notice = "This download's record was cleared, so Raiker stopped following it.";
    } else if (item.state === "cancelled") {
      notice = "Download cancelled. Your default model did not change.";
    } else if (item.state === "failed") {
      error = `The download did not finish (${item.error_code ?? "ollama_pull_failed"}). Your default model did not change. Check that Ollama is running and online, then try again.`;
    } else if (pick !== null) {
      await use(pick.model);
      return;
    }
    await read();
  }

  async function download(): Promise<void> {
    if (pick === null) return;
    step = "starting";
    notice = "";
    error = "";
    try {
      const started = await api.pullOllamaModel(pick.model);
      if (!alive) return;
      operation = started;
      step = "downloading";
      void follow(started.operation_id);
    } catch (e) {
      step = "idle";
      error = failure("The download could not be started", "Your default model did not change.", "Check that Ollama is running, then try again.", e);
    }
  }

  async function cancel(): Promise<void> {
    if (operation === null) return;
    const id = operation.operation_id;
    cancelling = true;
    error = "";
    try {
      await api.cancelModelOperation(id);
      await follow(id);
    } catch (e) {
      cancelling = false;
      error = failure("The download could not be cancelled", "It may still be running.", "Choose Cancel again.", e);
    }
  }

  /** Test the installed model, then make it the default. In that order. */
  async function use(model: string): Promise<void> {
    if (view === null) return;
    const profileId = view.profile_id;
    using = model;
    step = "testing";
    notice = "";
    error = "";
    try {
      const readiness = await api.checkModelReadiness(profileId, model);
      if (!alive) return;
      const check = readiness.ready ? await api.runModelCapabilityCheck(profileId, model) : null;
      if (!alive) return;
      if (check?.chat !== true) {
        const why = check === null
          ? `${readiness.summary} ${readiness.remediation}`.trim()
          : check.reachable ? "The model gave an empty reply." : "Ollama did not answer the test.";
        error = `${model} is on this computer but did not pass its test. ${why} Your default model did not change.`;
        step = "idle";
        await read();
        return;
      }
      await api.selectModel(profileId, model);
      if (!alive) return;
      step = "done";
      await onready?.(profileId, model);
    } catch (e) {
      if (!alive) return;
      step = "idle";
      error = failure(`${model} could not be set up`, "It stays on this computer.", "Try again, or choose it from the list below.", e);
      await read();
    }
  }

  async function getOllama(): Promise<void> {
    error = "";
    try {
      await openRuntimeInstaller("ollama");
      notice = "Opened Ollama's official download. Install and open it, then come back; Raiker will look again.";
      cancelReturn?.();
      cancelReturn = onReturnToApp(() => {
        cancelReturn = null;
        void lookAgain();
      });
    } catch {
      error = "Ollama's download page did not open. Nothing was installed. Allow pop-ups for Raiker, then try again.";
    }
  }

  let looking = $state(false);
  async function lookAgain(): Promise<void> {
    looking = true;
    try {
      // The rest of Raiker reads the remembered answer, so it is refreshed too.
      await api.detectLocalRuntimes().catch(() => null);
      await read();
      if (view?.state === "ready" || view?.state === "installed") notice = "";
    } finally {
      looking = false;
    }
  }
</script>

{#snippet other(label: string)}
  {#if onalternative}
    <button type="button" class="btn btn-ghost btn-sm" onclick={onalternative}>{label}</button>
  {:else}
    <a class="btn btn-ghost btn-sm" href="#/models?tab=add&source=huggingface">{label}</a>
  {/if}
{/snippet}

{#if view !== null || readError}
  <section class="card pick" aria-labelledby="local-pick-title" data-testid="local-model-pick">
    {#if view === null}
      <h3 id="local-pick-title">Recommended for this computer</h3>
      <p role="alert">{readError}</p>
      <div class="actions"><button type="button" class="btn btn-sm" onclick={() => void read()}>Check again</button></div>
    {:else if pick === null}
      <h3 id="local-pick-title">No recommended model fits this computer</h3>
      <p>
        {#if view.memory_bytes === null}
          Raiker could not measure this computer's memory, so it recommends no model.
        {:else}
          The smallest model on Raiker's list needs more memory than the {(view.memory_bytes / 1024 ** 3).toFixed(0)} GB here.
        {/if}
        Connect an account instead, or choose a smaller model file yourself.
      </p>
      <div class="actions">{@render other("Browse model files")}</div>
    {:else}
      <div class="head">
        <ProviderLogo provider="ollama" model={pick.model} size={30} />
        <div>
          <h3 id="local-pick-title">{pick.name}</h3>
          <p>Recommended for this computer. Runs here through Ollama; private and free.</p>
        </div>
      </div>
      <dl>
        <div><dt>Model</dt><dd><code>{view.installed_model ?? pick.model}</code></dd></div>
        <div><dt>Source</dt><dd><a href={pick.source} target="_blank" rel="noopener noreferrer">{source}</a></dd></div>
        <div>
          <dt>{view.installed_model ? "Download" : "Download size"}</dt>
          <dd>{view.installed_model ? "Already on this computer" : gigabytes(pick.download_bytes)}</dd>
        </div>
        <div><dt>Memory needed</dt><dd>{pick.min_memory_gb} GB</dd></div>
      </dl>

      {#if step === "downloading"}
        <div class="progress">
          <span role="status">
            {cancelling ? "Cancelling…" : operation?.progress_percent != null ? `Downloading ${operation.progress_percent}%` : "Downloading…"}
          </span>
          <progress max="100" value={operation?.progress_percent ?? undefined} aria-label={`Downloading ${pick.name}`}></progress>
          <button type="button" class="btn btn-sm" disabled={cancelling} onclick={() => void cancel()}>Cancel</button>
        </div>
        <p class="note">It keeps going if you leave this page. Raiker tests the model when it is here.</p>
      {:else if step === "testing"}
        <p role="status">Testing {using}. The first answer can take a minute while the model loads.</p>
      {:else if step === "done"}
        <p role="status"><span class="badge tone-ok">Ready</span> {using} answered its test and is your default model.</p>
      {:else if view.state === "installed" && view.installed_model}
        {@const installed = view.installed_model}
        <div class="actions">
          <button type="button" class="btn btn-primary btn-sm" onclick={() => void use(installed)}>Use {pick.name}</button>
          <span class="note">Raiker tests it, then makes it your default model.</span>
        </div>
      {:else if view.state === "no_disk"}
        <p>
          There is not enough free disk space. This needs {gigabytes(view.needed_bytes ?? pick.download_bytes)} free and
          {gigabytes(view.free_bytes ?? 0)} is free where Ollama keeps its models. Free some space, connect an account,
          or choose a smaller model file.
        </p>
        <div class="actions">
          <button type="button" class="btn btn-sm" disabled={looking} onclick={() => void lookAgain()}>Check again</button>
          {@render other("Browse model files")}
        </div>
      {:else if view.state === "server_missing"}
        <p>This model runs in Ollama, which was not found on this computer. Install Ollama first; the download comes from Ollama's own site.</p>
        <div class="actions">
          <button type="button" class="btn btn-primary btn-sm" onclick={() => void getOllama()}>Get Ollama</button>
          <button type="button" class="btn btn-sm" disabled={looking} onclick={() => void lookAgain()}>Check again</button>
          {@render other("Use a model file without Ollama")}
        </div>
      {:else if view.state === "server_stopped"}
        <p>Ollama is installed but not running. Open Ollama, then check again.</p>
        <div class="actions">
          <button type="button" class="btn btn-primary btn-sm" disabled={looking} onclick={() => void lookAgain()}>Check again</button>
          {@render other("Use a model file without Ollama")}
        </div>
      {:else}
        <div class="actions">
          <button type="button" class="btn btn-primary btn-sm" disabled={step === "starting"} onclick={() => void download()}>
            {step === "starting" ? "Starting…" : `Download ${pick.name}`}
          </button>
          <span class="note">Raiker tests it, then makes it your default model.</span>
        </div>
      {/if}
      {#if notice}<p role="status">{notice}</p>{/if}
      {#if error}<p role="alert" class="error">{error}</p>{/if}
      {#if readError}<p role="alert" class="error">{readError}</p>{/if}
    {/if}
  </section>
{/if}

<style>
  .pick { display: grid; gap: var(--space-3); margin-bottom: var(--space-4); }
  .head { display: flex; align-items: center; gap: var(--space-3); }
  h3, p, dl, dd { margin: 0; }
  .head p, .note { color: var(--text-2); font-size: var(--text-sm); }
  dl { display: flex; flex-wrap: wrap; gap: var(--space-2) var(--space-4); }
  dt { color: var(--text-3); font-size: var(--text-xs); }
  dd { overflow-wrap: anywhere; }
  .actions, .progress { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-2); }
  progress { flex: 1; min-width: 6rem; accent-color: var(--accent); }
  .error { color: var(--danger); }
</style>
