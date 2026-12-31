<!--
  A page running on this computer, shown beside the change being made to it.

  The frame is sandboxed: the page may run its own scripts and forms, and may
  not move this window, open others or start a download. It is another site to
  the browser (see `pagePreview.ts`), so it receives none of Raiker's cookies.
  Nothing loads until the owner chooses Open, and Raiker does not read the page:
  no part of it reaches the model.
-->
<script lang="ts">
  import { untrack } from "svelte";
  import { previewAddress, rememberedPreview, rememberPreview } from "../pagePreview";
  import Icon from "./Icon.svelte";

  let { repoId = null, revision = 0 }: { repoId?: string | null; revision?: number } = $props();

  // The desktop window opens only Raiker, so the link is a browser's alone.
  const desktop = "raikerDesktop" in window;
  let typed = $state("");
  let open = $state<{ shown: string; frame: string } | null>(null);
  let problem = $state<string | null>(null);
  let narrow = $state(false);
  let reloads = $state(0);
  let followTurns = $state(true);

  $effect(() => {
    const id = repoId;
    untrack(() => {
      typed = rememberedPreview(id);
      open = null;
      problem = null;
    });
  });

  // A finished turn may have changed the page on screen.
  $effect(() => {
    void revision;
    untrack(() => { if (open !== null && followTurns) reloads += 1; });
  });

  function show(event: SubmitEvent) {
    event.preventDefault();
    const address = previewAddress(typed, window.location);
    if (!address.ok) {
      problem = address.reason;
      open = null;
      return;
    }
    problem = null;
    typed = address.shown;
    open = { shown: address.shown, frame: address.frame };
    reloads += 1;
    rememberPreview(repoId, address.shown);
  }
</script>

<div class="page-preview" data-testid="page-preview">
  <form onsubmit={show}>
    <label class="sr-only" for="page-preview-address">Address of your page</label>
    <input id="page-preview-address" class="input" bind:value={typed} placeholder="localhost:5173" autocomplete="off" spellcheck="false" />
    <button type="submit" class="btn btn-sm">Open</button>
  </form>
  {#if problem}<p class="note" role="alert">{problem}</p>{/if}
  {#if open}
    <div class="tools">
      <button type="button" class="btn btn-ghost btn-sm" onclick={() => (reloads += 1)}><Icon name="refresh" size="sm" /> Reload</button>
      <button type="button" class="btn btn-ghost btn-sm" aria-pressed={narrow} onclick={() => (narrow = !narrow)}>Phone width</button>
      <label class="note"><input class="switch-input" type="checkbox" bind:checked={followTurns} /> Reload after each turn</label>
      {#if !desktop}<a class="btn btn-ghost btn-sm" href={open.shown} target="_blank" rel="noreferrer noopener">Open in a tab</a>{/if}
    </div>
    {#key `${open.frame} ${reloads}`}
      <iframe
        class:narrow
        title={`Preview of ${open.shown}`}
        src={open.frame}
        sandbox="allow-scripts allow-same-origin allow-forms"
        referrerpolicy="no-referrer"
      ></iframe>
    {/key}
    <p class="note">Blank? Check that your page is running at this address. Some pages refuse to be shown inside another; open those in your browser.</p>
  {:else}
    <p class="note">Start your page in Terminal, then enter its address. Only pages running on this computer can be shown, and Raiker does not read them.</p>
  {/if}
</div>

<style>
  .page-preview { display: grid; gap: var(--space-2); }
  form { display: flex; gap: var(--space-2); }
  .input { flex: 1; min-width: 0; }
  .tools { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-2); }
  .note { margin: 0; font-size: var(--text-xs); color: var(--text-3); }
  iframe { width: 100%; height: 65vh; border: 1px solid var(--border); border-radius: var(--r-md); background: var(--surface); }
  iframe.narrow { width: 390px; max-width: 100%; justify-self: center; }
</style>
