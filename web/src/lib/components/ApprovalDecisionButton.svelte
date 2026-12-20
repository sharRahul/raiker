<script lang="ts">
  let {
    decision,
    disabled = false,
    busy = false,
    recordOnly = false,
    shortcut = null,
    onclick,
  }: {
    decision: "approve" | "deny" | "task";
    disabled?: boolean;
    busy?: boolean;
    recordOnly?: boolean;
    /** A key that also makes this decision while focus is in the card. */
    shortcut?: string | null;
    onclick: () => void;
  } = $props();

  const label = $derived(
    decision === "deny" ? "Don't do this"
      : decision === "task" ? "Allow for this task…"
      : busy ? "Recording decision…"
      : recordOnly ? "Approve once (record only)" : "Approve once",
  );
</script>

<button type="button" class="btn btn-sm" class:btn-primary={decision === "approve"}
  disabled={disabled || busy} aria-keyshortcuts={shortcut ?? undefined} {onclick}
  >{label}{#if shortcut}<kbd aria-hidden="true">{shortcut}</kbd>{/if}</button>

<style>
  button { white-space: nowrap; }
  kbd {
    margin-inline-start: var(--space-2);
    font: inherit;
    font-size: var(--text-xs);
    opacity: 0.65;
  }
</style>
