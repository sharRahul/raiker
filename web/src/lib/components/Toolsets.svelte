<script lang="ts">
  /**
   * Permissions › Toolsets — the owner's named lists of tools.
   *
   * A set narrows what a turn is offered. Nothing on this page turns a
   * permission on, so a tool that is off stays off inside every set. The three
   * built-in sets are read-only; Copy starts the owner's own from one.
   */
  import FormDialog from "./FormDialog.svelte";
  import { ApiError, api } from "../api";
  import { failure } from "../errorCopy";
  import type { ToolsetTool, ToolsetView } from "../generated/apiContract";

  const REASONS: Record<string, string> = {
    toolset_name_required: "Give the toolset a name.",
    toolset_name_too_long: "A name can be at most 40 characters.",
    toolset_description_too_long: "The description is too long. Shorten it, then save again.",
    toolset_name_taken: "You already have a toolset with that name.",
    toolset_tools_required: "Choose at least one tool.",
    toolset_in_use: "A channel uses this toolset. Choose another for that channel first, then remove it.",
    too_many_toolsets: "You have the most toolsets one account can keep. Remove one first.",
    unknown_toolset: "This toolset was removed in another tab.",
  };

  let toolsets = $state<ToolsetView[]>([]);
  let tools = $state<ToolsetTool[]>([]);
  let loadError = $state<string | null>(null);
  let loaded = $state(false);

  // The dialog: `null` is closed; `"new"` adds; an id edits that set.
  let editing = $state<string | null>(null);
  let name = $state("");
  let description = $state("");
  let chosen = $state<string[]>([]);
  let saving = $state(false);
  let formError = $state<string | null>(null);
  let confirmingRemove = $state(false);

  const groups = $derived([...new Set(tools.map((tool) => tool.group))].map((group) => ({
    group, tools: tools.filter((tool) => tool.group === group),
  })));
  const current = $derived(toolsets.find((set) => set.toolset_id === editing) ?? null);

  async function load() {
    loadError = null;
    try {
      const view = await api.toolsets();
      toolsets = Array.isArray(view?.toolsets) ? view.toolsets : [];
      tools = Array.isArray(view?.tools) ? view.tools : [];
    } catch (e) {
      loadError = failure("Your toolsets could not be read", "Conversations keep the toolset they have.", "Choose Retry to read them again.", e);
    } finally {
      loaded = true;
    }
  }
  void load();

  function open(id: string, from: ToolsetView | null, asCopy = false) {
    editing = id;
    name = from ? (asCopy ? `${from.name} copy`.slice(0, 40) : from.name) : "";
    description = from?.description ?? "";
    chosen = [...(from?.tools ?? [])];
    formError = null;
    confirmingRemove = false;
  }

  function summary(set: ToolsetView): string {
    if (set.problem !== null) return "Could not be read: offers no optional tools. Edit it to choose its tools again, or remove it.";
    const uses = [
      ...set.used_by_channels,
      ...(set.used_by_conversations > 0 ? [`${set.used_by_conversations} conversation${set.used_by_conversations === 1 ? "" : "s"}`] : []),
    ];
    return `${set.tools.length} tools${uses.length > 0 ? ` · Used by ${uses.join(", ")}` : ""}`;
  }

  async function change(action: () => Promise<unknown>, title: string, kept: string) {
    saving = true;
    formError = null;
    try {
      await action();
      editing = null;
      await load();
    } catch (e) {
      const code = e instanceof ApiError ? (e.reasonCode ?? "") : "";
      formError = REASONS[code] ?? failure(title, kept, "Try again.", e);
    } finally {
      saving = false;
    }
  }

  function save() {
    const id = editing;
    if (id === null) return;
    const body = { name: name.trim(), description: description.trim(), tools: [...chosen] };
    void change(() => (id === "new" ? api.createToolset(body) : api.updateToolset(id, body)), "The toolset was not saved", "Nothing was changed.");
  }

  function remove() {
    const id = editing;
    if (id === null || id === "new") return;
    void change(() => api.deleteToolset(id), "The toolset was not removed", "It is still in use where it was.");
  }
</script>

<section class="panel" aria-labelledby="toolsets-h" data-testid="toolsets">
  <h2 id="toolsets-h">Toolsets</h2>
  <p class="lede">A toolset limits a conversation or a channel to some of your tools. It never turns a permission on, and anything that asks you first still asks. Choose one from Tools in Chat or Build.</p>
  {#if loadError}
    <p class="error" role="alert">{loadError}</p>
    <button type="button" class="btn btn-sm" onclick={() => void load()}>Retry</button>
  {:else if loaded}
    <ul aria-label="Toolsets">
      {#each toolsets as set (set.toolset_id)}
        <li>
          <span class="what">
            <span class="name">{set.name}{#if set.builtin}<span class="badge">Built in</span>{/if}</span>
            {#if set.description}<span>{set.description}</span>{/if}
            <span class="uses">{summary(set)}</span>
          </span>
          <button type="button" class="btn btn-ghost btn-sm" aria-label={`Copy ${set.name}`} onclick={() => open("new", set, true)}>Copy</button>
          {#if !set.builtin}
            <button type="button" class="btn btn-sm" aria-label={`Edit ${set.name}`} onclick={() => open(set.toolset_id, set)}>Edit</button>
          {/if}
        </li>
      {/each}
    </ul>
    <button type="button" class="btn btn-sm" onclick={() => open("new", null)}>Add toolset</button>
  {:else}
    <p class="lede">Reading…</p>
  {/if}
</section>

{#if editing !== null}
  <FormDialog title={editing === "new" ? "Add toolset" : `Edit ${current?.name ?? "toolset"}`} busy={saving} onclose={() => { if (!saving) editing = null; }}>
    <label class="field">
      Name
      <input class="input" bind:value={name} maxlength="40" placeholder="Read only" autocomplete="off" />
    </label>
    <label class="field">
      Description <span class="optional">(optional)</span>
      <input class="input" bind:value={description} maxlength="200" />
    </label>
    <p class="lede" role="status">{chosen.length} of {tools.length} tools chosen. A tool that is off in Permissions stays off.</p>
    {#each groups as group (group.group)}
      <fieldset>
        <legend>{group.group}</legend>
        {#each group.tools as tool (tool.tool)}
          <label class="check"><input type="checkbox" value={tool.tool} bind:group={chosen} />{tool.label}</label>
        {/each}
      </fieldset>
    {/each}
    {#if formError}<p class="error" role="alert">{formError}</p>{/if}
    {#if confirmingRemove}
      <p class="lede" role="status">{current && current.used_by_conversations > 0
        ? `${current.used_by_conversations} conversation${current.used_by_conversations === 1 ? " uses" : "s use"} this toolset. They will have no optional tools until you choose another there.`
        : "No conversation uses this toolset."}</p>
    {/if}
    <div class="dialog-actions">
      {#if editing !== "new"}
        {#if confirmingRemove}
          <button type="button" class="btn btn-sm btn-danger" disabled={saving} onclick={remove}>Remove {current?.name}</button>
          <button type="button" class="btn btn-ghost btn-sm" disabled={saving} onclick={() => (confirmingRemove = false)}>Keep</button>
        {:else}
          <button type="button" class="btn btn-ghost btn-sm" disabled={saving} onclick={() => (confirmingRemove = true)}>Remove…</button>
        {/if}
      {/if}
      <span class="spacer"></span>
      <button type="button" class="btn btn-ghost btn-sm" disabled={saving} onclick={() => (editing = null)}>Cancel</button>
      <button type="button" class="btn btn-primary btn-sm" disabled={saving || !name.trim() || chosen.length === 0} onclick={save}>{saving ? "Saving…" : "Save"}</button>
    </div>
  </FormDialog>
{/if}

<style>
  .panel { padding: var(--space-4); border: 1px solid var(--border); border-radius: var(--r-lg); background: var(--surface); }
  h2 { margin: 0; font-size: var(--text-lg); }
  .lede { margin: var(--space-2) 0 0; color: var(--text-2); font-size: var(--text-sm); }
  ul { list-style: none; margin: var(--space-3) 0; padding: 0; }
  li { display: flex; align-items: center; gap: var(--space-2); min-height: 52px; padding-block: var(--space-2); border-top: 1px solid var(--border); }
  li:first-child { border-top: none; }
  .what { flex: 1; min-width: 0; display: grid; gap: 0.1rem; color: var(--text-2); font-size: var(--text-sm); overflow-wrap: anywhere; }
  .name { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-2); color: var(--text-1); font-weight: 650; }
  .uses { color: var(--text-3); font-size: var(--text-xs); }
  .field { display: grid; gap: 0.3rem; margin-bottom: var(--space-4); font-weight: 650; }
  .optional { color: var(--text-3); font-weight: 400; }
  fieldset { display: grid; grid-template-columns: repeat(auto-fit, minmax(13rem, 1fr)); gap: var(--space-2); margin: var(--space-4) 0 0; padding: 0; border: 0; }
  legend { margin-bottom: var(--space-1); padding: 0; font-weight: 650; }
  .check { display: flex; align-items: center; gap: var(--space-2); font-size: var(--text-sm); }
  .dialog-actions { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-2); margin-top: var(--space-5); }
  .spacer { flex: 1; }
  .error { margin: var(--space-3) 0 0; color: var(--danger); font-size: var(--text-sm); }
</style>
