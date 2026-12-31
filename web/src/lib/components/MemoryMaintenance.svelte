<script lang="ts">
  /**
   * Review 07 §4 — memory maintenance, reviewed before anything changes.
   *
   * "Check" reads a preview: near-copies of one fact (the newest stays) and
   * expired memories, each with where it came from. Nothing changes until the
   * owner ticks items and applies them. A memory edited since the preview is
   * skipped and named, never overwritten.
   */
  import { explain } from "../explain";
  import { localDate } from "../format";
  import { api } from "../api";
  import type { MemoryMaintenancePreview, MaintenanceItem } from "../generated/apiContract";
  import { failure } from "../errorCopy";

  let { onchanged }: { onchanged?: () => void | Promise<void> } = $props();

  let preview = $state<MemoryMaintenancePreview | null>(null);
  let picked = $state<Record<string, boolean>>({});
  let busy = $state(false);
  let notice = $state<string | null>(null);
  let problem = $state<string | null>(null);

  const SOURCES: Record<string, string> = {
    owner: "you told Raiker",
    human_correction: "your correction",
    human_approved_proposal: "a suggestion you approved",
    auto_remembered: "kept from a conversation",
    user_import: "an import",
  };
  const source = (item: MaintenanceItem) => SOURCES[item.source] ?? (item.source.replaceAll("_", " ") || "unknown");
  const SKIPS: Record<string, string> = {
    memory_changed_since_preview: "it changed since you checked",
    memory_gone: "it is no longer there",
    kept_memory_gone: "the copy to keep is no longer there",
    memory_not_expired: "it has not expired",
  };

  const empty = $derived(preview !== null && preview.duplicates.length === 0 && preview.expired.length === 0);
  const count = $derived(Object.values(picked).filter(Boolean).length);

  async function check(): Promise<void> {
    busy = true; problem = null; notice = null;
    try {
      preview = await api.memoryMaintenancePreview();
      picked = {};
    } catch (error) {
      problem = failure("Memory was not checked", "Nothing was changed.", "Try again.", error);
    } finally { busy = false; }
  }

  async function apply(): Promise<void> {
    if (preview === null || count === 0) return;
    const changes = [
      ...preview.duplicates.flatMap((group) => group.merge
        .filter((item) => picked[item.memory_id])
        .map((item) => ({ action: "merge" as const, memory_id: item.memory_id, keep_id: group.keep.memory_id, revision: item.revision }))),
      ...preview.expired
        .filter((item) => picked[item.memory_id])
        .map((item) => ({ action: "archive" as const, memory_id: item.memory_id, revision: item.revision })),
    ];
    busy = true; problem = null; notice = null;
    try {
      const result = await api.applyMemoryMaintenance({ changes });
      const applied = result.applied.length;
      const skipped = result.skipped.map((skip) => SKIPS[skip.reason] ?? skip.reason.replaceAll("_", " "));
      notice = [
        applied ? `${applied} change${applied === 1 ? "" : "s"} applied. Merged copies stay in each memory's history; archived ones can be restored.` : "Nothing was changed.",
        skipped.length ? `Skipped ${skipped.length}: ${[...new Set(skipped)].join("; ")}. Check again to see the current state.` : "",
      ].filter(Boolean).join(" ");
      preview = await api.memoryMaintenancePreview();
      picked = {};
      await onchanged?.();
    } catch (error) {
      problem = failure("The changes were not applied", "Memory is unchanged.", "Check again, then retry.", error);
    } finally { busy = false; }
  }
</script>

<div class="maintenance">
  <h3>Tidy memory</h3>
  <p use:explain>Find the same fact remembered twice and memories that have expired. Nothing changes until you choose what to apply.</p>
  <button type="button" class="btn btn-soft btn-sm" disabled={busy} onclick={() => void check()}>{preview ? "Check again" : "Check memory"}</button>

  {#if empty}
    <p class="note" role="status">Nothing to tidy: no near-copies and nothing expired.</p>
  {:else if preview}
    {#if preview.duplicates.length}
      <h4>Said twice</h4>
      <ul>
        {#each preview.duplicates as group (group.keep.memory_id)}
          <li>
            <p class="keep">Keeps: “{group.keep.text}” <span>· {source(group.keep)}</span></p>
            {#each group.merge as item (item.memory_id)}
              <label><input type="checkbox" bind:checked={picked[item.memory_id]} /> Merge “{item.text}” <span>· {source(item)}</span></label>
            {/each}
          </li>
        {/each}
      </ul>
    {/if}
    {#if preview.expired.length}
      <h4>Expired</h4>
      <p class="note">Already left out of answers. Archiving moves them out of the list; you can restore them.</p>
      <ul>
        {#each preview.expired as item (item.memory_id)}
          <li><label><input type="checkbox" bind:checked={picked[item.memory_id]} /> Archive “{item.text}” <span>· {source(item)}{item.expires_at ? ` · expired ${localDate(new Date(item.expires_at))}` : ""}</span></label></li>
        {/each}
      </ul>
    {/if}
    <button type="button" class="btn btn-soft btn-sm" disabled={busy || count === 0} onclick={() => void apply()}>
      {count ? `Apply ${count} change${count === 1 ? "" : "s"}` : "Apply"}
    </button>
  {/if}
  {#if notice}<p class="note" role="status">{notice}</p>{/if}
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
</div>

<style>
  .maintenance{display:grid;gap:var(--space-2);justify-items:start}
  h3,h4,p{margin:0}
  h4{font-size:var(--text-sm);color:var(--text-1)}
  ul{list-style:none;margin:0;padding:0;display:grid;gap:var(--space-2);width:100%}
  li{display:grid;gap:var(--space-1)}
  label{display:flex;gap:var(--space-2);align-items:baseline;font-size:var(--text-sm);color:var(--text-1)}
  span,.keep span{color:var(--text-2)}
  .keep{font-size:var(--text-sm);color:var(--text-2)}
  .note{color:var(--text-2);font-size:var(--text-sm)}
  .problem{color:var(--danger);font-size:var(--text-xs)}
</style>
