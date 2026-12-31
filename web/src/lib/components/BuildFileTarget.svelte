<!--
  In Build's composer: a warning when the file a request names is ambiguous.

  The conversation's project and the selected repository can be different
  folders that each hold a README.md. When the draft names such a file, this
  says which one the turn means, as the server resolves it. Otherwise it shows
  nothing: the header already names the repository. It is a statement: the
  turn's own path rules still decide.
-->
<script lang="ts">
  import { api } from "../api";
  import type { BuildFileTarget } from "../generated/apiContract";
  import { mentionedFile } from "../fileMention";

  let {
    draft,
    openPath = null,
    folder,
    projectId = null,
    revision = 0,
  }: {
    draft: string;
    /** The file open in the side pane, used when the draft names none. */
    openPath?: string | null;
    folder: string;
    projectId?: string | null;
    revision?: number;
  } = $props();

  const named = $derived(mentionedFile(draft) ?? openPath);
  let target = $state<BuildFileTarget | null>(null);

  $effect(() => {
    const path = named;
    void folder;
    void revision;
    target = null;
    if (path === null) return;
    let cancelled = false;
    const id = projectId;
    // The draft changes on every key; the question is about a settled name.
    const timer = setTimeout(() => {
      api.buildFileTarget(path, id)
        .then((value) => { if (!cancelled) target = value; })
        .catch(() => { /* No answer is not a claim about the file. */ });
    }, 250);
    return () => { cancelled = true; clearTimeout(timer); };
  });

  const place = $derived(folder === "." ? "the workspace folder" : folder);
</script>

{#if target?.path && target.others.length > 0}
  <div class="file-target" data-testid="build-file-target">
    <p class="mismatch" role="status">
      {target.exists ? "This turn means" : "No file yet at"} <code>{target.path}</code>.
      {target.exists ? "Another file has this name" : "The file with this name is elsewhere"}:
      {#each target.others as other (other.path)}<code>{other.path}</code> ({other.where === "project" ? "the project's folder" : "the workspace folder"}). {/each}
      Edits go to <code>{place}</code>.
    </p>
  </div>
{/if}

<style>
  .file-target { font-size: var(--text-xs); }
  code { overflow-wrap: anywhere; color: var(--text-2); }
  .mismatch { margin: 0; color: var(--text-1); padding: var(--space-2); border: 1px solid var(--warn-border); border-radius: var(--r-sm); background: var(--warn-soft); }
</style>
