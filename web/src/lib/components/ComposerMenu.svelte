<script lang="ts">
  /**
   * The completion menu above a composer (B19 / C14).
   *
   * One component for both kinds of completion — the slash-command list and the
   * `@`-mention path list — because they are the same interaction: a filtered
   * list, an active row, arrows and Enter, Escape to leave. Two components would
   * mean two keyboard behaviours to keep in step, and the second one would drift.
   *
   * It renders nothing when there is nothing to offer, with one deliberate
   * exception: a `notice` is shown *instead* of rows. An `@` that can find
   * nothing because the code map was never built is a different fact from an `@`
   * that matched no file, and a menu that showed the same emptiness for both
   * would send the owner looking for a file that is simply not indexed.
   */
  import Icon from "./Icon.svelte";
  import type { IconName } from "../icons";

  /**
   * Governed refusals are written with Markdown emphasis, because most surfaces
   * that show them render Markdown. This one does not — it is a plain-text row
   * above a textarea — so the markers have to come off rather than reach the
   * owner as literal asterisks around the control they are being pointed at.
   */
  function plain(text: string): string {
    return text.replace(/\*\*(.+?)\*\*/g, "$1").replace(/(^|\s)\*(\S.*?)\*/g, "$1$2");
  }

  export interface MenuItem {
    /** Inserted or run when chosen. */
    id: string;
    /** What the row reads as. */
    label: string;
    /** What may follow a command, e.g. `[first message]`. */
    hint?: string;
    /** The quieter second line. Optional — a path needs none. */
    detail?: string;
    /** ADR-0005 — the labelled group this row belongs to (*Personas*, *Files*). */
    group?: string;
    /** What choosing it does: insert text (the default), pick a persona, or put an MCP resource's text in. */
    kind?: "persona" | "mcp-resource";
  }

  let {
    items = [],
    active = 0,
    heading = "",
    notice = null,
    onchoose,
  }: {
    items?: MenuItem[];
    active?: number;
    heading?: string;
    /** Shown instead of rows when the list cannot be filled, with its reason. */
    notice?: { text: string; href?: string; linkLabel?: string } | null;
    onchoose: (item: MenuItem) => void;
  } = $props();

  // Group labels only when the list holds more than one group; a list of
  // files alone is already named by its heading.
  const grouped = $derived(new Set(items.map((item) => item.group).filter(Boolean)).size > 1);

  // 2026-12-13 — one icon per command group, so the list scans by shape.
  const GROUP_ICON: Record<string, IconName> = {
    Conversation: "chat",
    Turn: "play",
    "Model and files": "models",
    Work: "tasks",
    "Your skills": "spark",
    Help: "help",
  };
  function rowIcon(item: MenuItem): IconName | null {
    return item.group ? (GROUP_ICON[item.group] ?? null) : null;
  }
</script>

{#if notice !== null}
  <div class="composer-menu menu-surface" role="status">
    <p class="menu-notice">
      <Icon name="info" size="sm" />
      <span>
        {plain(notice.text)}
        {#if notice.href}<a href={notice.href}>{notice.linkLabel ?? "Open"}</a>{/if}
      </span>
    </p>
  </div>
{:else if items.length > 0}
  <div class="composer-menu menu-surface">
    <!-- Group labels already name the rows; the heading would be a second title. -->
    {#if heading && !grouped}<p class="menu-heading">{heading}</p>{/if}
    <ul role="listbox" aria-label={heading || "Suggestions"}>
      {#each items as item, index (item.id)}
        {#if grouped && item.group && item.group !== items[index - 1]?.group}
          <li class="menu-group" role="presentation">{item.group}</li>
        {/if}
        <li>
          <button
            type="button"
            class="menu-row menu-item"
            class:active={index === active}
            role="option"
            aria-selected={index === active}
            onmousedown={(event) => {
              // `mousedown`, not `click`: the textarea must not lose focus
              // before the choice lands, or the caret position it is inserted
              // at is gone by the time we use it.
              event.preventDefault();
              onchoose(item);
            }}
          >
            {#if rowIcon(item)}<span class="row-icon" aria-hidden="true"><Icon name={rowIcon(item)!} size="sm" /></span>{/if}
            <span class="row-label">{item.label}{#if item.hint}<span class="row-hint">{item.hint}</span>{/if}</span>
            {#if item.detail}<span class="row-detail">{item.detail}</span>{/if}
          </button>
        </li>
      {/each}
    </ul>
  </div>
{/if}

<style>
  .row-hint { color: var(--text-3); font-weight: 400; margin-left: 0.35em; }
  /* 2026-12-13 — floats above the composer card instead of filling it, so
     the prompt and its controls stay in view while the list is open. */
  .composer-menu {
    position: absolute;
    left: 0;
    bottom: calc(100% + 0.4rem);
    z-index: var(--z-popover);
    width: min(34rem, 100%);
    margin: 0;
    border: 1px solid var(--border);
    border-radius: var(--r-md);
    background: var(--surface);
    box-shadow: var(--shadow-2);
    overflow: hidden;
  }
  .menu-heading {
    margin: 0;
    padding: 0.35rem 0.6rem;
    border-bottom: 1px solid var(--border);
    color: var(--text-3);
    font-size: var(--text-2xs);
  }
  ul {
    list-style: none;
    margin: 0;
    padding: 0.2rem;
    /* About twelve rows before it scrolls, never taller than half the screen. */
    max-height: min(25rem, 50vh);
    overflow-y: auto;
  }
  .menu-row {
    display: flex;
    align-items: center;
    gap: 0.5rem;
    width: 100%;
    /* One line per command: the global menu-item minimum height made each
       row a full control tall, so five rows filled the menu. */
    min-height: 0;
    padding: 0.32rem 0.5rem;
    border: 0;
    border-radius: var(--r-sm);
    background: transparent;
    color: var(--text-1);
    font: inherit;
    font-size: var(--text-sm);
    text-align: left;
    cursor: pointer;
  }
  .menu-group {
    padding: 0.35rem 0.45rem 0.15rem;
    color: var(--text-3);
    font-size: var(--text-2xs);
    font-weight: 600;
  }
  .menu-row:hover { background: var(--sunken); }
  .menu-row.active { background: color-mix(in srgb, var(--accent) 14%, transparent); }
  .row-icon { display: inline-flex; color: var(--accent); flex: none; }
  .row-label { flex: none; font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .row-detail {
    min-width: 0;
    color: var(--text-3);
    font-size: var(--text-xs);
    font-weight: 400;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .menu-notice {
    display: flex;
    align-items: flex-start;
    gap: 0.4rem;
    margin: 0;
    padding: 0.45rem 0.6rem;
    color: var(--text-2);
    font-size: var(--text-sm);
    line-height: 1.5;
  }
  .menu-notice a { color: var(--accent); margin-left: 0.25rem; }
</style>
