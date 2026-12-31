<script lang="ts">
  /**
   * Notes follow-up — the full graph screen.
   *
   * The whole notebook's links, with a filter by name or folder, a choice to
   * show notes that link nowhere, and a cap so a large notebook stays legible
   * (most-connected first). Beside the picture, the same notes as a list
   * sorted by links, so every note is reachable by keyboard and screen reader
   * without reading the drawing.
   */
  import { api } from "../api";
  import { failure } from "../errorCopy";
  import { isPhone } from "../phone.svelte";
  import { filterGraph, graphLabel, labelsThatFit, noteHref, ringLayout, graphViewBox, type GraphEdge, type GraphNode } from "../notes";

  const LIMIT = 150;
  /** Two rings: as many as a phone can draw at a size that reads and taps. */
  const PHONE_LIMIT = 16;
  const phone = $derived(isPhone());
  /** On a phone the boards sit under this list, so it starts short. */
  const PHONE_ROWS = 8;
  let allRows = $state(false);
  let nodes = $state<GraphNode[]>([]);
  let edges = $state<GraphEdge[]>([]);
  let unresolved = $state<string[]>([]);
  let loaded = $state(false);
  let problem = $state<string | null>(null);
  let filter = $state("");
  let orphans = $state(false);
  let focus = $state<string | null>(null);

  async function load() {
    problem = null;
    try {
      const graph = await api.notes.graph();
      nodes = Array.isArray(graph?.nodes) ? graph.nodes : [];
      edges = Array.isArray(graph?.edges) ? graph.edges : [];
      unresolved = Array.isArray(graph?.unresolved) ? graph.unresolved : [];
    } catch (error) {
      problem = failure("The notebook graph could not be read", "Your notes are unchanged.", "Choose Retry to read it again.", error);
    } finally {
      loaded = true;
    }
  }
  void load();

  const listed = $derived(filterGraph(nodes, edges, { filter, orphans, limit: LIMIT }));
  const view = $derived(phone ? filterGraph(nodes, edges, { filter, orphans, limit: PHONE_LIMIT }) : listed);
  const rows = $derived(phone && !allRows ? listed.nodes.slice(0, PHONE_ROWS) : listed.nodes);
  const layout = $derived(ringLayout(view.nodes.map((node) => node.path)));
  const neighbours = $derived(
    focus === null
      ? null
      : new Set(view.edges.flatMap((edge) => (edge.source === focus ? [edge.target] : edge.target === focus ? [edge.source] : [])).concat(focus)),
  );
  /** Pointing at a note names it in full, then as many of its neighbours as fit. */
  const labelled = $derived(
    labelsThatFit(
      neighbours === null ? view.nodes : view.nodes.filter((node) => neighbours.has(node.path)).sort((a, b) => Number(b.path === focus) - Number(a.path === focus)),
      layout,
      focus,
    ),
  );
  const unlinked = $derived(nodes.length - filterGraph(nodes, edges, { limit: nodes.length || 1 }).nodes.length);
</script>

<section class="graph" aria-labelledby="notes-graph-h" data-testid="notes-graph">
  <header>
    <h2 id="notes-graph-h">Graph</h2>
    <label class="filter">
      <span class="sr-only">Filter notes</span>
      <input type="search" bind:value={filter} placeholder="Filter by name or folder" aria-label="Filter notes" />
    </label>
    <label class="check"><input type="checkbox" bind:checked={orphans} /> Show notes without links{unlinked ? ` (${unlinked})` : ""}</label>
  </header>
  {#if problem}
    <p class="problem" role="alert">{problem}</p>
    <button type="button" class="btn btn-sm" onclick={() => void load()}>Retry</button>
  {:else if !loaded}
    <p class="muted">Reading…</p>
  {:else if view.nodes.length === 0}
    <p class="muted">{nodes.length === 0 ? "No notes yet." : filter ? "No note matches that filter." : "No note links to another yet. Link with [[Note name]]."}</p>
  {:else}
    {#if phone && view.hidden > 0}
      <p class="muted">The drawing shows the {view.nodes.length} most-connected notes.</p>
    {:else if view.hidden > 0}
      <p class="muted">Showing the {view.nodes.length} most-connected notes; {view.hidden} more match. Narrow the filter to see them.</p>
    {/if}
    <div class="body">
      <!-- 2026-12-14 sweep — a group, not an image: an image hides its
           contents, and these are links you can tab to. Each names its note,
           since a label is drawn only for some nodes. -->
      <svg viewBox={graphViewBox(layout, phone ? 40 : 80)} role="group" aria-label={`Note graph: ${view.nodes.length} notes and ${view.edges.length} links`}>
        {#each view.edges as edge (`${edge.source}>${edge.target}`)}
          <line
            x1={layout[edge.source].x} y1={layout[edge.source].y} x2={layout[edge.target].x} y2={layout[edge.target].y}
            class:dim={neighbours !== null && !(neighbours.has(edge.source) && neighbours.has(edge.target))}
          />
        {/each}
        {#each view.nodes as node (node.path)}
          <a href={noteHref(node.path)} aria-label={`${node.name}, ${node.degree} ${node.degree === 1 ? "link" : "links"}`} onmouseenter={() => (focus = node.path)} onmouseleave={() => (focus = null)} onfocus={() => (focus = node.path)} onblur={() => (focus = null)}>
            {#if phone}<circle class="reach" cx={layout[node.path].x} cy={layout[node.path].y} r="21" />{/if}
            <circle cx={layout[node.path].x} cy={layout[node.path].y} r={3 + Math.min(node.degree, 6)} class:dim={neighbours !== null && !neighbours.has(node.path)} />
            {#if labelled.has(node.path)}
              <text x={layout[node.path].x} y={layout[node.path].y + 16} text-anchor="middle">{focus === node.path ? node.name : graphLabel(node.name)}</text>
            {/if}
          </a>
        {/each}
      </svg>
      <ol class="ranked" aria-label="Notes by links">
        {#each rows as node (node.path)}
          <li><a href={noteHref(node.path)} onmouseenter={() => (focus = node.path)} onmouseleave={() => (focus = null)}>{node.name}</a><small>{node.degree} {node.degree === 1 ? "link" : "links"}</small></li>
        {/each}
      </ol>
      {#if rows.length < listed.nodes.length}
        <button type="button" class="btn btn-sm all" onclick={() => (allRows = true)}>Show all {listed.nodes.length} notes</button>
      {/if}
    </div>
    {#if unresolved.length}
      <p class="muted">Not yet written: {#each unresolved.slice(0, 12) as target, i (target)}{i ? ", " : ""}<a href={noteHref(target)}>{target}</a>{/each}{unresolved.length > 12 ? ` and ${unresolved.length - 12} more` : ""}.</p>
    {/if}
  {/if}
</section>

<style>
  .graph { margin-top: var(--space-5); display: grid; gap: var(--space-3); }
  header { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-3); }
  h2 { margin: 0; font-size: var(--text-lg); }
  .filter input { min-height: 36px; padding: 0 0.7rem; border: 1px solid var(--border-strong); border-radius: var(--r-md); background: var(--surface); color: var(--text-1); font: inherit; }
  .check { display: flex; align-items: center; gap: var(--space-2); font-size: var(--text-sm); color: var(--text-2); }
  .body { display: grid; grid-template-columns: minmax(0, 2fr) minmax(12rem, 1fr); gap: var(--space-4); align-items: start; }
  svg { width: 100%; height: auto; border: 1px solid var(--border); border-radius: var(--r-md); background: var(--surface); }
  line { stroke: var(--border-strong); stroke-width: 1; }
  circle { fill: var(--accent); }
  text { fill: var(--text-2); font-size: 12px; paint-order: stroke; stroke: var(--surface); stroke-width: 3px; }
  .dim { opacity: 0.18; }
  a:focus-visible circle { stroke: var(--focus-ring); stroke-width: 3; }
  .ranked { margin: 0; padding: 0; list-style: none; max-height: 32rem; overflow: auto; font-size: var(--text-sm); }
  .ranked li { display: flex; justify-content: space-between; gap: var(--space-2); padding: 0.3rem 0; border-top: 1px solid var(--border); }
  .ranked li:first-child { border-top: none; }
  .ranked small { color: var(--text-3); white-space: nowrap; }
  @media (max-width: 40rem) {
    .filter { flex: 1 1 100%; }
    .filter input { width: 100%; min-height: 2.75rem; }
    .check { min-height: 2.75rem; }
    .body { grid-template-columns: minmax(0, 1fr); }
    .all { justify-self: start; min-height: 2.75rem; }
    .reach { fill: transparent; }
    .ranked { max-height: none; }
    .ranked li { align-items: center; padding: 0; }
    .ranked a { flex: 1; min-width: 0; padding: 0.7rem 0; overflow-wrap: anywhere; }
  }
  .muted { color: var(--text-2); font-size: var(--text-sm); margin: 0; }
  .problem { color: var(--danger); font-size: var(--text-sm); margin: 0; }
</style>
