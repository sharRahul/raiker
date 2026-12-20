<script lang="ts">
  /**
   * B5 — one **Check Raiker** button, as `hermes doctor` and Claude Code's
   * `/doctor` do: the installation, this computer, the default model (one real
   * request), file editing and the command sandbox, each with one fix. It reads
   * and changes nothing; the only change is a fix the owner presses. The same
   * checks run on the command line as `raiker doctor`.
   */
  import { api } from "../api";
  import type { SetupCheck } from "../apiTypes";
  import { isAvailable } from "../capabilityModel";
  import { sandboxEnforced } from "../postures";
  import GateTurnOn from "./GateTurnOn.svelte";

  type Row = { id: string; label: string; state: "pass" | "warn" | "fail" | "info"; detail: string; fix?: { href: string; label: string }; gate?: string };

  let rows = $state<Row[] | null>(null);
  let running = $state(false);
  let error = $state<string | null>(null);

  const problems = $derived((rows ?? []).filter((row) => row.state === "fail" || row.state === "warn"));

  function fromCheck(check: SetupCheck, fallback: { href: string; label: string }): Row {
    return {
      id: check.id,
      label: check.label,
      state: check.state,
      detail: check.remedy && check.state !== "pass" ? `${check.detail} ${check.remedy}` : check.detail,
      ...(check.state === "fail" || check.state === "warn" ? { fix: fallback } : {}),
    };
  }

  async function model(): Promise<Row> {
    // The model in force — the one Models shows as "Model in use" and chat
    // runs on. Setup's first choice is only the fallback: changing the default
    // on Models does not rewrite it, and a check of that one tested the wrong model.
    const models = await api.models().catch(() => null);
    const inForce = (models?.chat_profiles ?? models?.profiles ?? []).find((profile) => profile.selected);
    const setup = inForce ? { selected_profile_id: inForce.profile_id, selected_model: inForce.model } : await api.setup();
    if (!setup.selected_profile_id || !setup.selected_model) {
      return { id: "model", label: "Default model", state: "fail", detail: "No default model is chosen.", fix: { href: "#/models", label: "Choose a model" } };
    }
    const check = await api.checkModelReadiness(setup.selected_profile_id, setup.selected_model);
    return check.ready
      ? { id: "model", label: `Default model: ${check.model}`, state: "pass", detail: "It answered a test request." }
      : { id: "model", label: `Default model: ${check.model}`, state: "fail", detail: check.remediation || check.summary, fix: { href: "#/models", label: "Fix in Models" } };
  }

  async function fileEditing(): Promise<Row> {
    const gate = await api.capabilityGate("file_write_execution");
    return isAvailable(gate)
      ? { id: "files", label: "File editing", state: "pass", detail: "On. Each change asks first unless you chose Accept edits." }
      : { id: "files", label: "File editing", state: "warn", detail: "Off, so Raiker cannot change files.", gate: "file_write_execution" };
  }

  async function sandbox(): Promise<Row> {
    const view = await api.commandSandbox();
    return sandboxEnforced(view)
      ? { id: "sandbox", label: "Command sandbox", state: "pass", detail: "Enforced: commands run inside it." }
      : { id: "sandbox", label: "Command sandbox", state: "info", detail: "Not set up. Commands still ask first; Work in the sandbox needs it.", fix: { href: "#/settings?tab=security", label: "Set it up" } };
  }

  async function settle(label: string, work: () => Promise<Row | Row[]>): Promise<Row[]> {
    try {
      const answer = await work();
      return Array.isArray(answer) ? answer : [answer];
    } catch {
      return [{ id: label, label, state: "warn", detail: "This check could not run.", fix: { href: "#/diagnostics", label: "Open Diagnostics" } }];
    }
  }

  export async function run(): Promise<void> {
    running = true;
    error = null;
    try {
      const parts = await Promise.all([
        settle("Installation", async () => (await api.verifySetup()).checks.map((c) => fromCheck(c, { href: "#/diagnostics", label: "Open Diagnostics" }))),
        settle("This computer", async () => (await api.setupSystem()).checks.map((c) => fromCheck(c, { href: "#/diagnostics", label: "Open Diagnostics" }))),
        settle("Default model", model),
        settle("File editing", fileEditing),
        settle("Command sandbox", sandbox),
      ]);
      rows = parts.flat();
      try { localStorage.setItem("raiker.checked_at", new Date().toISOString()); } catch { /* private mode */ }
    } catch {
      error = "The checks could not run.";
    } finally {
      running = false;
    }
  }
</script>

<section class="check-raiker" aria-labelledby="check-raiker-title">
  <div class="head">
    <h2 id="check-raiker-title">Check Raiker</h2>
    <button type="button" class="btn btn-primary btn-sm" disabled={running} onclick={() => void run()}>
      {running ? "Checking…" : rows === null ? "Check Raiker" : "Check again"}
    </button>
  </div>
  {#if rows === null && !running}
    <p class="lead">Tests the installation, this computer, your default model, file editing and the sandbox in one go.</p>
  {/if}
  {#if error}<p role="alert">{error}</p>{/if}
  {#if rows !== null}
    <p class="lead" role="status">
      {problems.length === 0 ? "Everything works." : `${problems.length} thing${problems.length === 1 ? "" : "s"} to fix.`}
    </p>
    <ul aria-label="Check results">
      {#each rows as row, index (`${index}:${row.id}`)}
        <li data-state={row.state}>
          <span class="state">{row.state === "pass" ? "OK" : row.state === "info" ? "Note" : row.state === "warn" ? "Check" : "Fix"}</span>
          <strong>{row.label}</strong>
          <span class="detail">{row.detail}</span>
          {#if row.gate}<GateTurnOn capability={row.gate} />{:else if row.fix}<a href={row.fix.href}>{row.fix.label}</a>{/if}
        </li>
      {/each}
    </ul>
  {/if}
</section>

<style>
  .check-raiker { display: grid; gap: var(--space-2); }
  .head { display: flex; align-items: center; justify-content: space-between; gap: var(--space-2); }
  h2 { margin: 0; font-size: var(--text-md); }
  .lead { margin: 0; color: var(--text-2); font-size: var(--text-sm); }
  ul { list-style: none; margin: 0; padding: 0; display: grid; gap: 0.35rem; }
  li { display: grid; grid-template-columns: 3.5rem 1fr; gap: 0.15rem 0.5rem; align-items: baseline; padding: 0.45rem 0.55rem; border: 1px solid var(--border); border-radius: var(--r-sm); font-size: var(--text-sm); }
  li > :not(.state) { grid-column: 2; }
  .state { grid-row: span 3; font-size: var(--text-xs); font-weight: 650; color: var(--text-3); }
  li[data-state="fail"] .state { color: var(--danger, var(--warn)); }
  li[data-state="warn"] .state { color: var(--warn); }
  li[data-state="pass"] .state { color: var(--success, var(--text-2)); }
  .detail { color: var(--text-2); font-size: var(--text-xs); }
</style>
