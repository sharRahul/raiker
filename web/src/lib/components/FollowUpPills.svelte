<script lang="ts">
  /*
   * 03 Composer execution states — the follow-ups queued for a running turn,
   * each in the owner's own words with the state the runtime reported:
   * Queued, Read, or Not read when the turn ended before reaching them.
   */
  import Icon from "./Icon.svelte";
  import type { RunningTurn } from "../runningTurn.svelte";

  let { control, onuse }: { control: RunningTurn; onuse: (text: string) => void } = $props();

  // The one queued follow-up being edited in place, and its draft words.
  let editing = $state<number | null>(null);
  let editText = $state("");

  const queued = $derived(control.followUps.filter((item) => item.state === "queued"));

  function order(): { id: number; text: string }[] {
    return queued.map((item) => ({ id: item.id, text: item.text }));
  }
  function move(id: number, by: -1 | 1) {
    const list = order();
    const at = list.findIndex((item) => item.id === id);
    const to = at + by;
    if (at < 0 || to < 0 || to >= list.length) return;
    [list[at], list[to]] = [list[to] as { id: number; text: string }, list[at] as { id: number; text: string }];
    void control.editQueued(list);
  }
  function remove(id: number) {
    void control.editQueued(order().filter((item) => item.id !== id));
  }
  async function save(id: number) {
    const list = order().map((item) => (item.id === id ? { ...item, text: editText } : item));
    if (await control.editQueued(list)) editing = null;
  }

  const WORDS = { pending: "Sending…", queued: "Queued", read: "Read", unread: "Not read" } as const;
</script>

{#if control.followUps.length > 0}
  <ul class="follow-ups" aria-label="Follow-ups for the running turn">
    {#each control.followUps as item (item.id)}
      <li class="follow-up follow-up-{item.state}">
        <Icon name={item.state === "read" ? "check" : item.state === "queued" ? "clock" : "info"} size="sm" />
        {#if editing === item.id}
          <input
            class="follow-up-edit"
            aria-label="Edit follow-up"
            bind:value={editText}
            onkeydown={(event) => {
              if (event.key === "Enter") { event.preventDefault(); void save(item.id); }
              if (event.key === "Escape") { event.preventDefault(); editing = null; }
            }}
          />
          <button type="button" class="btn btn-ghost btn-sm" disabled={control.busy} onclick={() => void save(item.id)}>Save</button>
        {:else}
          <span class="follow-up-text" title={item.text}>{item.text}</span>
          <span class="follow-up-state">{WORDS[item.state]}</span>
        {/if}
        {#if item.state === "queued" && editing !== item.id}
          {@const at = queued.findIndex((held) => held.id === item.id)}
          <button type="button" class="pill-dismiss" aria-label={`Edit "${item.text.slice(0, 40)}"`} disabled={control.busy}
            onclick={() => { editing = item.id; editText = item.text; }}><Icon name="pencil" size="sm" /></button>
          {#if queued.length > 1}
            <button type="button" class="pill-dismiss" aria-label={`Move "${item.text.slice(0, 40)}" earlier`} disabled={control.busy || at === 0}
              onclick={() => move(item.id, -1)}><Icon name="chevron-up" size="sm" /></button>
            <button type="button" class="pill-dismiss" aria-label={`Move "${item.text.slice(0, 40)}" later`} disabled={control.busy || at === queued.length - 1}
              onclick={() => move(item.id, 1)}><Icon name="chevron-down" size="sm" /></button>
          {/if}
          <button type="button" class="pill-dismiss" aria-label={`Remove "${item.text.slice(0, 40)}"`} disabled={control.busy}
            onclick={() => remove(item.id)}><Icon name="x" size="sm" /></button>
        {/if}
        {#if item.state === "unread"}
          <button
            type="button"
            class="btn btn-ghost btn-sm"
            onclick={() => {
              control.dismiss(item.id);
              onuse(item.text);
            }}>Use as next message</button
          >
          <button
            type="button"
            class="pill-dismiss"
            aria-label={`Dismiss "${item.text.slice(0, 40)}"`}
            onclick={() => control.dismiss(item.id)}
          ><Icon name="x" size="sm" /></button>
        {/if}
      </li>
    {/each}
  </ul>
{/if}

<style>
  .follow-ups {
    list-style: none;
    margin: 0;
    padding: 0;
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-1);
  }
  .follow-up {
    display: inline-flex;
    align-items: center;
    gap: var(--space-1);
    max-width: 100%;
    min-height: 1.75rem;
    padding: 0 var(--space-2);
    border: 1px solid var(--border);
    border-radius: var(--r-pill);
    background: var(--surface);
    font-size: var(--text-xs);
    color: var(--text-2);
  }
  .follow-up-text {
    min-width: 0;
    max-width: 24rem;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    color: var(--text-1);
  }
  .follow-up-state { color: var(--text-3); }
  .follow-up-edit {
    min-width: 12rem;
    border: none;
    background: transparent;
    font: inherit;
    color: var(--text-1);
    outline: none;
  }
  .follow-up-unread { border-color: var(--warn-border); }
  .follow-up-unread .follow-up-state { color: var(--warn-text); }
  .pill-dismiss {
    display: inline-grid;
    place-items: center;
    width: 1.5rem;
    height: 1.5rem;
    padding: 0;
    border: 0;
    border-radius: var(--r-pill);
    background: transparent;
    color: var(--text-2);
    cursor: pointer;
  }
  .pill-dismiss:hover { background: var(--sunken); }
  .pill-dismiss:focus-visible { outline: 2px solid var(--accent); outline-offset: 1px; }
</style>
