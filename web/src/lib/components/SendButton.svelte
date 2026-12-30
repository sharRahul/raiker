<script lang="ts">
  /**
   * The composer's primary action, drawn once for every page: an arrow, whose
   * accessible name says what the press does and whose tooltip adds the key
   * ("Send (↵)"). Outside a composer the word is printed beside it.
   */
  import Icon from "./Icon.svelte";
  import { uiPrefs } from "../prefs.svelte";
  import { sendKeyGlyph } from "../sendKey";

  let {
    label = "Send",
    busyLabel = "",
    disabled = false,
    title,
    keyHint = sendKeyGlyph(uiPrefs.sendKey),
  }: {
    label?: string;
    /** What is happening now ("Saving…"); empty while nothing is. */
    busyLabel?: string;
    disabled?: boolean;
    title?: string;
    /** The key that sends, printed after the word. Decorative. */
    keyHint?: string;
  } = $props();
</script>

<button
  type="submit"
  class="btn btn-primary send"
  class:has-key={keyHint !== ""}
  data-mode="send"
  {disabled}
  title={title ?? (busyLabel || (keyHint ? `${label} (${keyHint})` : label))}
  aria-label={busyLabel || label}
>
  <Icon name={busyLabel ? "clock" : "arrow-up"} size="sm" />
  <span class="send-label">{busyLabel || label}</span>
  {#if keyHint && !busyLabel}<kbd class="send-key" aria-hidden="true">{keyHint}</kbd>{/if}
</button>

<style>
  .send-key {
    font: inherit;
    font-size: 0.8em;
    opacity: 0.72;
    margin-left: 0.1rem;
    background: none;
    border: 0;
    padding: 0;
  }
</style>
