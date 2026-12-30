<script lang="ts">
  import ChatView from "../views/ChatView.svelte";
  import Icon from "./Icon.svelte";
  import { openPlaceInNewWindow } from "../desktopShell";
  import { besideChat, closeBeside } from "../besideChat.svelte";
  import type { ProjectsList } from "../apiTypes";

  /**
   * The conversation pinned beside the main one (`besideChat.svelte.ts`).
   * A full Chat in "beside" mode; the header says what it is and offers the two
   * things a second pane needs: make it the main one, or close it. Closing
   * never stops a turn — a running conversation keeps running and is reopened
   * from Recent chats like any other.
   */
  let {
    sessionId,
    projects = null,
    onProjectsChanged,
    onswap,
  }: {
    sessionId: string | null;
    projects?: ProjectsList | null;
    onProjectsChanged?: () => void;
    onswap: () => void;
  } = $props();
</script>

<aside class="beside-pane" aria-label="Pinned conversation" class:focused={besideChat.focused === "beside"}>
  <header class="beside-bar">
    <span class="beside-label"><Icon name="chat" size="sm" /> Pinned beside</span>
    <button type="button" class="btn btn-ghost btn-sm" onclick={onswap} title="Open this conversation as the main one, and pin the main one here">
      Make main
    </button>
    {#if sessionId !== null}
      <button type="button" class="btn btn-ghost btn-sm" onclick={() => { openPlaceInNewWindow(`#/new-chat?session=${encodeURIComponent(sessionId ?? "")}`); closeBeside(); }}>
        New window
      </button>
    {/if}
    <button type="button" class="btn btn-ghost btn-sm icon-only" aria-label="Close pinned conversation" onclick={closeBeside}>
      <Icon name="x" size="sm" />
    </button>
  </header>
  <div class="beside-body">
    <ChatView pane="beside" {sessionId} {projects} {onProjectsChanged} visible={true} />
  </div>
</aside>

<style>
  .beside-pane {
    display: flex;
    flex-direction: column;
    min-width: 0;
    min-height: 0;
    border-left: 1px solid var(--border);
    background: var(--bg);
  }
  .beside-bar {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    padding: var(--space-2) var(--space-3);
    border-bottom: 1px solid var(--border);
  }
  .beside-label {
    display: inline-flex;
    align-items: center;
    gap: var(--space-1);
    margin-right: auto;
    color: var(--text-2);
    font-size: var(--text-sm);
    font-weight: 600;
  }
  .beside-body {
    flex: 1;
    min-height: 0;
    overflow: auto;
    padding: var(--space-4) var(--space-3);
    --content-h: calc(var(--view-h) - var(--topbar-h) - var(--space-4) * 2 - 2.6rem);
  }
</style>
