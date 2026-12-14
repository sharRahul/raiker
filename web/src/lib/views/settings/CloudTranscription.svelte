<script lang="ts">
  /**
   * 2026-12-14 — opt-in cloud transcription, for a computer too small for a
   * local speech engine.
   *
   * Off unless the owner picks a service here, and only services they already
   * connected as a model provider are offered: the key is reused, never asked
   * for again. Choosing one is the whole consent; the disclosure under the
   * microphone names the service from then on.
   */
  import { onMount } from "svelte";
  import { api, ApiError } from "../../api";
  import type { SpeechRuntimeView } from "../../apiTypes";

  const SERVICES = [
    { id: "openai-hosted", label: "OpenAI", note: "whisper-1 by default" },
    { id: "groq-hosted", label: "Groq", note: "whisper-large-v3-turbo by default; fast" },
  ] as const;

  const REFUSAL: Record<string, string> = {
    speech_cloud_not_connected: "Connect that provider under Models first; its key is reused here.",
    speech_cloud_revoked: "Hosted models are switched off, so nothing is sent to the cloud.",
    speech_cloud_unknown_provider: "That service is not supported for transcription.",
    speech_cloud_destination_refused: "Cloud transcription requires the provider's standard address. This connection uses a different destination.",
  };

  let runtime = $state<SpeechRuntimeView | null>(null);
  let connected = $state<Set<string>>(new Set());
  let busy = $state(false);
  let problem = $state<string | null>(null);
  let notice = $state<string | null>(null);

  onMount(async () => {
    try {
      const [speech, models] = await Promise.all([api.speechRuntime(), api.models()]);
      runtime = speech.runtime;
      connected = new Set(
        models.profiles.filter((profile) => profile.connection_configured === true).map((profile) => profile.profile_id),
      );
    } catch {
      problem = "Cloud transcription settings could not be read.";
    }
  });

  const chosen = $derived(runtime?.cloud_profile_id ?? "");

  async function choose(profileId: string) {
    if (busy) return;
    busy = true;
    problem = null;
    notice = null;
    try {
      runtime = (await api.saveSpeechRuntime({ cloud_profile_id: profileId })).runtime;
      notice = profileId
        ? `Dictation is now sent to ${runtime.cloud_label} to be transcribed.`
        : "Cloud transcription is off. Nothing is sent anywhere.";
    } catch (error) {
      problem =
        error instanceof ApiError ? REFUSAL[error.reasonCode ?? ""] ?? "That could not be saved." : "That could not be saved.";
    } finally {
      busy = false;
    }
  }
</script>

<section class="settings-card" aria-labelledby="voice-cloud-heading" data-testid="voice-cloud">
  <div class="card-heading"><h3 id="voice-cloud-heading">Transcribe in the cloud</h3></div>
  <p class="description">
    For a computer too small for a speech engine. Your recording is sent to the service you pick, with the key you
    already connected under Models, and is not kept by Raiker. Leave this off to keep audio on this computer.
  </p>
  {#if runtime}
    <fieldset class="profiles">
      <legend class="sr-only">Cloud transcription service</legend>
      <label class="profile">
        <input type="radio" name="voice-cloud" value="" checked={chosen === ""} disabled={busy} onchange={() => choose("")} />
        <span><strong>Off</strong><span class="meta">Audio stays on this computer.</span></span>
      </label>
      {#each SERVICES as service (service.id)}
        {@const ready = connected.has(service.id)}
        <label class="profile" class:muted={!ready}>
          <input type="radio" name="voice-cloud" value={service.id} checked={chosen === service.id}
            disabled={busy || (!ready && chosen !== service.id)} onchange={() => choose(service.id)} />
          <span>
            <strong>{service.label}</strong>
            <span class="meta">{ready ? service.note : "Not connected — add it under Models first"}</span>
          </span>
        </label>
      {/each}
    </fieldset>
  {/if}
  {#if problem}<p class="notice error" role="alert">{problem}</p>{/if}
  {#if notice}<p class="meta" role="status">{notice}</p>{/if}
</section>

<style>
  .profiles { border: 0; padding: 0; margin: var(--space-3) 0 0; display: grid; gap: var(--space-2); }
  .profile { display: flex; gap: var(--space-3); align-items: flex-start; padding: var(--space-2) var(--space-3); border: 1px solid var(--border); border-radius: var(--r-md); cursor: pointer; }
  .profile > span { display: grid; gap: .15rem; }
  .profile.muted { opacity: 0.65; cursor: default; }
  .meta { color: var(--text-3); font-size: var(--text-sm); }
  .notice.error { color: var(--danger); }
</style>
