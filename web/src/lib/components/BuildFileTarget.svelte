<!--
  Above Build's composer: which file the request means and where edits go.

  The conversation's project and the selected repository can be different
  folders that each hold a README.md. This states the folder that would receive
  edits and, once the draft names a file, that file's resolved path, as the
  server resolves it. It is a statement: the turn's own path rules still decide.
-->
<script lang="ts">
  import { api } from "../api";
  import type { BuildFileTarget } from "../generated/apiContract";
  import { mentionedFile } from "../fileMention";

  let {
    draft,
    openPath = null,
    folder,
    project = null,
    projectId = null,
    revision = 0,
  }: {
    draft: string;
    /** The file open in the side pane, used when the draft names none. */
    openPath?: string | null;
    folder: string;
    project?: string | null;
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

<div class="file-target" data-testid="build-file-target">
  <p>
    <span>Edits go to <code>{place}</code></span>
    {#if project}<span>Conversation in {project}</span>{/if}
    {#if target?.path}
      <span>{target.exists ? "File" : "No file yet at"} <code>{target.path}</code></span>
    {/if}
  </p>
  {#if target?.path && target.others.length > 0}
    <p class="mismatch" role="status">
      {target.exists ? "Another file has this name" : "The file with this name is elsewhere"}:
      {#each target.others as other (other.path)}<code>{other.path}</code> ({other.where === "project" ? "the project's folder" : "the workspace folder"}). {/each}
      This turn works in <code>{place}</code>.
    </p>
  {/if}
</div>

<style>
  .file-target { font-size: var(--text-xs); color: var(--text-3); display: grid; gap: var(--space-1); }
  p { margin: 0; display: flex; flex-wrap: wrap; gap: 0.2rem var(--space-3); }
  code { overflow-wrap: anywhere; color: var(--text-2); }
  .mismatch { display: block; color: var(--text-1); padding: var(--space-2); border: 1px solid var(--warn-border); border-radius: var(--r-sm); background: var(--warn-soft); }
</style>
