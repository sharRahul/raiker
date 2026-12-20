<script lang="ts">
  /**
   * B4 — a call refused only because its switch is off offers to turn that
   * switch on where the refusal is, behind a confirmation. Turning it on uses
   * the same governed route Permissions uses and changes only the switch: the
   * decision mode is untouched, so what asked before still asks. A switch that
   * needs a typed confirmation or a threat-model acknowledgement is not turned
   * on here; the owner is sent to its row in Permissions.
   */
  import { api } from "../api";
  import { canEnable, capabilityLabel, enableableTargets, requiresStepUpToken } from "../capabilityModel";

  let { capability }: { capability: string } = $props();

  let stage = $state<"idle" | "confirm" | "busy" | "done" | "elsewhere">("idle");
  let error = $state<string | null>(null);
  let target = $state<string | null>(null);
  const label = $derived(capabilityLabel(capability));
  const permissionsHref = $derived(`#/capabilities?item=${encodeURIComponent(capability)}`);

  async function start(): Promise<void> {
    error = null;
    try {
      const gate = await api.capabilityGate(capability);
      const stepUp =
        (gate.requires_human_confirmation ?? requiresStepUpToken(capability)) ||
        ((gate.requires_threat_model_ack ?? false) && !(gate.threat_model_ack_recorded ?? false));
      const targets = enableableTargets(gate);
      target = targets.includes("enabled_runtime") ? "enabled_runtime" : (targets[0] ?? null);
      if (stepUp || !canEnable(gate) || target === null) {
        stage = "elsewhere";
        return;
      }
      stage = "confirm";
    } catch {
      stage = "elsewhere";
    }
  }

  async function turnOn(): Promise<void> {
    if (target === null) return;
    stage = "busy";
    try {
      await api.setCapabilityState(capability, { target_state: target, reason: "Turned on from a refusal in chat" });
      stage = "done";
    } catch {
      error = "It could not be turned on here.";
      stage = "elsewhere";
    }
  }
</script>

<span class="gate-turn-on">
  {#if stage === "idle"}
    <button type="button" class="btn btn-ghost btn-sm" onclick={() => void start()}>Turn on {label}</button>
  {:else if stage === "confirm" || stage === "busy"}
    <span role="group" aria-label={`Turn on ${label}`}>
      Turn on {label}? Changes still ask you first.
      <button type="button" class="btn btn-primary btn-sm" disabled={stage === "busy"} onclick={() => void turnOn()}>Turn on</button>
      <button type="button" class="btn btn-ghost btn-sm" disabled={stage === "busy"} onclick={() => (stage = "idle")}>Cancel</button>
    </span>
  {:else if stage === "done"}
    <span role="status">{label} is on. Ask again to retry.</span>
  {:else}
    <span>{#if error}{error} {/if}<a href={permissionsHref}>Turn it on in Permissions</a></span>
  {/if}
</span>

<style>
  .gate-turn-on {
    display: inline-flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2);
    font-size: var(--text-xs);
    color: var(--text-2);
  }
  .gate-turn-on span[role="group"] {
    display: inline-flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2);
  }
</style>
