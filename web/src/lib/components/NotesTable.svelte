<script lang="ts">
  /**
   * Notes follow-up — Bases-style property views.
   *
   * Every note as a row and the properties it has as columns, read from the
   * notes' own front matter. Filter by one property (and a value), sort by
   * name, modified time or any property, and choose which properties show.
   * A view only reads: nothing here changes a note.
   */
  import { localDate } from "../format";
  import { api } from "../api";
  import { failure } from "../errorCopy";
  import { noteHref, propertyText, propertyView, type PropertyRow } from "../notes";

  let keys = $state<string[]>([]);
  let rows = $state<PropertyRow[]>([]);
  let loaded = $state(false);
  let problem = $state<string | null>(null);
  let filterKey = $state("");
  let filterValue = $state("");
  let sortKey = $state("name");
  let descending = $state(false);
  let shown = $state<string[]>([]);

  async function load() {
    problem = null;
    try {
      const table = await api.notes.properties();
      keys = Array.isArray(table?.keys) ? table.keys : [];
      rows = Array.isArray(table?.rows) ? (table.rows as PropertyRow[]) : [];
      shown = keys.slice(0, 4);
    } catch (error) {
      problem = failure("Note properties could not be read", "Your notes are unchanged.", "Choose Retry to read them again.", error);
    } finally {
      loaded = true;
    }
  }
  void load();

  const view = $derived(propertyView(rows, { filterKey, filterValue, sortKey, descending }));
  function sortBy(key: string) {
    if (sortKey === key) descending = !descending;
    else { sortKey = key; descending = false; }
  }
  const sortState = (key: string) => (sortKey === key ? (descending ? "descending" : "ascending") : "none");
</script>

<section class="table-view" aria-labelledby="notes-table-h" data-testid="notes-table">
  <header>
    <h2 id="notes-table-h">Properties</h2>
    {#if keys.length > 0}
      <label>Only notes with
        <select bind:value={filterKey} aria-label="Filter property">
          <option value="">any properties</option>
          {#each keys as key (key)}<option value={key}>{key}</option>{/each}
        </select>
      </label>
      {#if filterKey}
        <input type="search" bind:value={filterValue} placeholder="containing…" aria-label="Filter value" />
      {/if}
    {/if}
  </header>
  {#if problem}
    <p class="problem" role="alert">{problem}</p>
    <button type="button" class="btn btn-sm" onclick={() => void load()}>Retry</button>
  {:else if !loaded}
    <p class="muted">Reading…</p>
  {:else if keys.length === 0}
    <p class="muted">No note has properties yet. Add them as front matter at the top of a note, between <code>---</code> lines.</p>
  {:else}
    <fieldset class="columns">
      <legend>Columns</legend>
      {#each keys as key (key)}
        <label class="check"><input type="checkbox" value={key} bind:group={shown} /> {key}</label>
      {/each}
    </fieldset>
    <p class="muted" aria-live="polite">{view.length} of {rows.length} notes</p>
    <div class="scroll">
      <table>
        <thead>
          <tr>
            <th aria-sort={sortState("name")}><button type="button" onclick={() => sortBy("name")}>Note</button></th>
            {#each keys.filter((key) => shown.includes(key)) as key (key)}
              <th aria-sort={sortState(key)}><button type="button" onclick={() => sortBy(key)}>{key}</button></th>
            {/each}
            <th aria-sort={sortState("modified")}><button type="button" onclick={() => sortBy("modified")}>Modified</button></th>
          </tr>
        </thead>
        <tbody>
          {#each view as row (row.path)}
            <tr>
              <td><a href={noteHref(row.path)}>{row.name}</a></td>
              {#each keys.filter((key) => shown.includes(key)) as key (key)}<td>{propertyText(row.properties[key])}</td>{/each}
              <td>{localDate(new Date(row.mtime * 1000))}</td>
            </tr>
          {/each}
        </tbody>
      </table>
    </div>
  {/if}
</section>

<style>
  .table-view { margin-top: var(--space-5); display: grid; gap: var(--space-3); }
  header { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-3); }
  h2 { margin: 0; font-size: var(--text-lg); }
  header label { display: flex; align-items: center; gap: var(--space-2); font-size: var(--text-sm); color: var(--text-2); }
  select, input[type="search"] { min-height: 36px; padding: 0 0.6rem; border: 1px solid var(--border-strong); border-radius: var(--r-md); background: var(--surface); color: var(--text-1); font: inherit; }
  .columns { border: 0; padding: 0; margin: 0; display: flex; flex-wrap: wrap; gap: var(--space-3); font-size: var(--text-sm); }
  .columns legend { font-weight: 650; padding: 0; margin-bottom: var(--space-1); }
  .check { display: flex; align-items: center; gap: var(--space-1); }
  .scroll { overflow-x: auto; }
  table { width: 100%; border-collapse: collapse; font-size: var(--text-sm); }
  th, td { text-align: left; padding: 0.4rem 0.6rem; border-bottom: 1px solid var(--border); vertical-align: top; }
  th button { all: unset; cursor: pointer; font-weight: 650; }
  th button:focus-visible { outline: 3px solid var(--focus-ring); outline-offset: 2px; }
  th[aria-sort="ascending"] button::after { content: " ↑"; }
  th[aria-sort="descending"] button::after { content: " ↓"; }
  .muted { color: var(--text-2); font-size: var(--text-sm); margin: 0; }
  .problem { color: var(--danger); font-size: var(--text-sm); margin: 0; }
</style>
