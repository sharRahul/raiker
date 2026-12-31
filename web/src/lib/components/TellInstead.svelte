<script lang="ts">
  /**
   * "No, and here is what to do instead": the owner's own words, opened from a
   * numbered choice. Enter sends, Shift+Enter starts a new line, Escape goes
   * back to the choices with nothing decided.
   */
  import { onMount, tick } from "svelte";

  let {
    id,
    label = "What should Raiker do instead?",
    send,
    busy = false,
    onsend,
    oncancel,
  }: {
    id: string;
    label?: string;
    /** The send button's words: what sending decides. */
    send: string;
    busy?: boolean;
    onsend: (text: string) => void;
    oncancel: () => void;
  } = $props();

  let text = $state("");
  let box = $state<HTMLTextAreaElement | null>(null);
  // Opened by the owner's own press, so the words can be typed straight away.
  onMount(() => void tick().then(() => box?.focus()));

  function submit() {
    if (!busy && text.trim() !== "") onsend(text.trim());
  }

  function onkeydown(event: KeyboardEvent) {
    event.stopPropagation();
    if (event.key === "Escape") {
      event.preventDefault();
      oncancel();
    } else if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      submit();
    }
  }
</script>

<div class="tell">
  <label for={id}>{label}</label>
  <textarea {id} rows="2" maxlength="2000" bind:this={box} bind:value={text} disabled={busy} {onkeydown}></textarea>
  <div class="actions">
    <button type="button" class="btn btn-ghost btn-sm" disabled={busy} onclick={oncancel}>Back</button>
    <button type="button" class="btn btn-primary btn-sm" disabled={busy || text.trim() === ""} onclick={submit}>{send}</button>
  </div>
</div>

<style>
  .tell { display: grid; gap: var(--space-2); }
  label { font-size: var(--text-sm); font-weight: 500; color: var(--text-1); }
  textarea { width: 100%; box-sizing: border-box; padding: var(--space-2) var(--space-3); border: 1px solid var(--border-strong); border-radius: var(--r-sm); background: var(--surface); color: var(--text-1); font: inherit; font-size: var(--text-sm); resize: vertical; }
  .actions { display: flex; justify-content: flex-end; gap: var(--space-2); }
</style>
