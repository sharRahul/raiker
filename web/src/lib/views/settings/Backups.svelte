<script lang="ts">
  /*
   * Settings › Backups — the copies Raiker makes of this workspace, and
   * restoring one somewhere new. It was a card at the foot of General, under
   * the account; a backup is a decision about your data, so it sits with
   * Privacy and Security now, and the backup reminder links straight here.
   */
  import BackupsCard from "../../components/BackupsCard.svelte";
  import { onAnotherDevice } from "../../phone.svelte";
  import MoveExportCard from "../../components/MoveExportCard.svelte";
</script>

<header class="section-heading">
  <h2>Backups</h2>
</header>

<BackupsCard />
{#if onAnotherDevice()}
  <p class="muted">To move Raiker to another machine, make the move file on the computer it runs on.</p>
{:else}
  <MoveExportCard />
{/if}

<style>
  .section-heading { margin-bottom: var(--space-3); }
  .section-heading h2 { margin: 0; }
  .muted { color: var(--text-2); font-size: var(--text-sm); }
</style>
