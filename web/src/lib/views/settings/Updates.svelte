<script lang="ts">
  import { localDateTime } from "../../format";
  import { failure } from "../../errorCopy";
  import { onMount } from "svelte";
  import Icon from "../../components/Icon.svelte";
  import { api } from "../../api";
  import { AFTER_DOWNLOAD, applyHostUpdate } from "../../hostUpdateApply";
  import type { UpdateStatusView } from "../../apiTypes";
  import { clientBuild, clientIsStale, describeBuild } from "../../buildIdentity";
  import { formatBytes } from "../../projectLifecycle";

  let update = $state<UpdateStatusView | null>(null);
  let busy = $state<"checking" | "applying" | null>(null);
  let notice = $state<string | null>(null);
  let confirm = $state(false);

  /**
   * The states, named as the different things they are.
   *
   * REM-SET-UPDATES — the page printed only the backend's sentence, so an
   * installation nobody had ever checked and one confirmed current a minute ago
   * both read as a paragraph of reassuring prose. Offered, verified, installed
   * and restart-required are not the same state, and the first of them is as far
   * as a *check* can get.
   */
  const STATE_LABELS: Record<string, string> = {
    source_checkout: "Not an installed release",
    no_channel: "No channel pinned",
    unsigned_build: "Not checked yet",
    not_checked: "Not checked yet",
    up_to_date: "Checked — nothing newer offered",
    available: "A newer release is offered",
    unreachable: "Channel unreachable — unknown",
  };

  /**
   * GCR-16 — the build identity, said once and in one place.
   *
   * "Installed version" was the only thing this page said about which Raiker
   * this is, and it was one of four numbers that disagreed. It now names the
   * commit the artifact was built from and when it was built, and it names the
   * build of the page reading it, because a browser holding a bundle cached from
   * before an update is exactly the state neither number describes on its own.
   */
  const buildLabel = $derived(
    update === null
      ? ""
      : describeBuild(update.installation.version, update.installation.commit),
  );
  const builtLabel = $derived(
    update === null || update.installation.built_at === null
      ? "Not recorded"
      : localDateTime(new Date(update.installation.built_at)),
  );
  /*
   * Beta plan §2 — which stage this build is, and whether its signature was
   * checked. Unsigned is said plainly: a closed beta may ship unsigned, and an
   * owner must be able to see which one they are running.
   */
  const stageLabel = $derived(
    update === null
      ? ""
      : /-(beta|rc)\b/i.test(update.installation.version)
        ? /-rc\b/i.test(update.installation.version) ? "Release candidate" : "Beta"
        : update.installation.packaged ? "Release" : "Development build",
  );
  const signatureLabel = $derived(
    update === null
      ? ""
      : update.installation.signed
        ? update.installation.signing_publisher === "self_signed"
          // IN-3 — the beta's Windows certificate is Raiker's own: the file is
          // signed and checked, but Windows names no trusted publisher.
          ? "Signed by Raiker (self-signed — Windows shows Unknown publisher)"
          : "Verified by Raiker"
        : update.installation.packaged ? "Unsigned build" : "Unsigned development build",
  );
  const stale = $derived(update !== null && clientIsStale(update.installation.version));

  const checkedLabel = $derived(
    update === null || update.checked_at === null
      ? "Never on this host"
      : localDateTime(new Date(update.checked_at)),
  );

  async function load() {
    notice = null;
    try { update = await api.hostUpdate(); }
    catch (error) { notice = failure("Update status could not be read", "The installed release status is unconfirmed.", "Choose Retry update status.", error); }
  }
  async function check() {
    busy = "checking"; notice = null;
    try { update = await api.checkHostUpdate(); notice = update.message; }
    catch (error) { notice = failure("The update check did not finish", "Whether a newer release is available is unknown.", "Check again when the release channel is reachable.", error); }
    finally { busy = null; }
  }
  async function apply() {
    busy = "applying"; notice = null;
    const outcome = await applyHostUpdate(confirm);
    if (outcome.status !== null) update = outcome.status;
    confirm = outcome.confirm;
    notice = outcome.message;
    busy = null;
  }
  async function setNotify(enabled: boolean) {
    if (update === null) return;
    const before = update.notify;
    update.notify = enabled;
    try { await api.setUpdateNotice({ enabled }); }
    catch (error) {
      update.notify = before;
      notice = failure("The setting was not saved", "Raiker keeps doing what it did before.", "Try again.", error);
    }
  }
  onMount(load);
</script>

<header class="section-heading"><h2>Updates</h2></header>
<section class="settings-card" aria-label="Raiker updates">
  <div class="card-heading"><h3>This version</h3></div>
  {#if update === null}
    {#if notice}
      <button class="secondary" onclick={load}>Retry update status</button>
    {:else}
      <p class="description">Loading update status…</p>
    {/if}
  {:else}
    <p class="description">{update.message}</p>
    {#if update.download}
      {#if update.download.notes}<p class="release-notes">{update.download.notes}</p>{/if}
      <p class="description">
        Update downloads the installer{update.download.size === null ? "" : ` (${formatBytes(update.download.size)})`} in your
        browser. Quit Raiker, then open the file. Your data is kept.
      </p>
      <a class="btn btn-primary" href={update.download.url} target="_blank" rel="noopener noreferrer" onclick={() => (notice = AFTER_DOWNLOAD)}>
        <Icon name="download" size="sm" /> Update
      </a>
    {/if}
    <dl>
      <div><dt>Installed build</dt><dd>{buildLabel}</dd></div>
      <div><dt>Release stage</dt><dd>{stageLabel}</dd></div>
      <div><dt>Signature</dt><dd>{signatureLabel}</dd></div>
      <div><dt>Built</dt><dd>{builtLabel}</dd></div>
      <div>
        <dt>This page</dt>
        <dd>
          {clientBuild === update.installation.version ? `${describeBuild(clientBuild, null)} (same as host)` : describeBuild(clientBuild, null)}
        </dd>
      </div>
      {#if update.channel}<div><dt>Channel</dt><dd>{update.channel.channel}</dd></div>{/if}
      {#if update.recovery_points.length}
        <!-- DEC-21 Updates — a rollback is only as good as whether that build can
             open this workspace's data. An older build refuses a database a newer
             one shaped, so each point says which it is, or that it is not known. -->
        <div>
          <dt>Recovery</dt>
          <dd>
            <ul class="points" data-testid="recovery-points">
              {#each update.recovery_points as point (point.path)}
                <li>
                  <strong>{point.version}</strong> —
                  {#if point.opens_this_workspace === true}
                    can open this workspace's data
                  {:else if point.opens_this_workspace === false}
                    would refuse this workspace's data, which a newer Raiker has changed; roll back only
                    with a backup taken before that update
                  {:else}
                    not known whether it can open this workspace's data
                  {/if}
                </li>
              {/each}
            </ul>
          </dd>
        </div>
      {/if}
      <!-- The licence was permanent prose at the foot of the
           navigation rail. It is a fact about the installation, read once, and
           this is where the rest of the facts about the installation are. -->
      <div><dt>Licence</dt><dd>Apache License, Version 2.0</dd></div>
    </dl>
    <!-- REM-SET-UPDATES — five different states, said as five different
         things. `Checked` is the one an owner cannot get from anywhere else:
         without it, "This is the newest release" reads the same whether it was
         confirmed a minute ago or never asked at all. -->
    <dl>
      <div>
        <dt>Update state</dt>
        <dd>{STATE_LABELS[update.state] ?? update.state}</dd>
      </div>
      <div>
        <dt>Last checked</dt>
        <dd>{checkedLabel}</dd>
      </div>
    </dl>
    {#if stale}
      <p class="notice" role="status">
        This page was loaded from an older build than the one now running. Reload
        Raiker so the page and the host are the same release.
      </p>
    {/if}
    {#if update.available}
      <p class="description">
        Version {update.available.version} is offered on the channel. Nothing has been downloaded
        yet: Raiker verifies the release metadata and the bundle's signature during the update,
        and replaces files only if both verify. If the new version changes the database, Raiker
        backs it up first; after that, this version can be rolled back to only with that backup.
      </p>
      <!-- DEC-21 Updates — what the update costs and what it changes, both read
           from the signed channel index before anything is fetched. A release
           published before either was recorded says so instead of guessing. -->
      <dl>
        <div><dt>Offered version</dt><dd>{update.available.version}</dd></div>
        <div><dt>Restart</dt><dd>Required to install this update.</dd></div>
        <div>
          <dt>Download size</dt>
          <dd>{update.available.size == null ? "Not stated by this release" : formatBytes(update.available.size)}</dd>
        </div>
      </dl>
      {#if update.available.notes}
        <h4 class="notes-heading">What this release changes</h4>
        <p class="release-notes">{update.available.notes}</p>
      {:else}
        <p class="description">This release does not say what it changes.</p>
      {/if}
      <button class="btn btn-primary" type="button" disabled={busy !== null} onclick={() => void apply()}>
        <Icon name="refresh" size="sm" /> {busy === "applying" ? "Starting update…" : confirm ? "Confirm update and restart" : "Update and restart"}
      </button>
    {/if}
  {/if}
  <button class="btn btn-ghost btn-sm" type="button" disabled={busy !== null} onclick={() => void check()}>
    <Icon name="refresh" size="sm" /> {busy === "checking" ? "Checking…" : "Check for updates"}
  </button>
  {#if notice}<p class="notice" role="status">{notice}</p>{/if}
  {#if update?.installation.packaged}
    <div class="setting-row">
      <div>
        <h3 id="notify-updates">Tell me about new versions</h3>
        <p>Looks once a day while Raiker is open. Nothing about you or your work is sent.</p>
      </div>
      <input
        class="switch-input" type="checkbox" role="switch" aria-labelledby="notify-updates"
        checked={update.notify} onchange={(e) => void setNotify(e.currentTarget.checked)}
      />
    </div>
  {/if}
</section>

<style>
  /* FIXED-1391 — this section rendered with no card and its terms stacked over
     their values, the one Settings page that did. The same card and the same
     label · value rows as Security and Privacy. */
  .section-heading { margin-bottom: var(--space-3); }
  .section-heading h2, .card-heading h3 { margin: 0; }
  .card-heading { margin-bottom: var(--space-2); }
  .card-heading :global(p) { color: var(--text-2); margin: 0.3rem 0 0; }
  .settings-card :global(dl) { display: grid; margin: var(--space-2) 0; }
  .settings-card :global(dl > div) { display: grid; grid-template-columns: minmax(9rem, 14rem) minmax(0, 1fr); gap: var(--space-3); align-items: baseline; padding: 0.55rem 0; border-top: 1px solid var(--border); }
  .settings-card :global(dl > div:first-child) { border-top: 0; }
  .settings-card :global(dt) { color: var(--text-2); font-size: var(--text-sm); }
  .settings-card :global(dd) { margin: 0; color: var(--text-1); font-size: var(--text-sm); overflow-wrap: anywhere; }
  .points { margin: 0; padding: 0; list-style: none; display: grid; gap: 0.2rem; }
  .setting-row { display: flex; justify-content: space-between; align-items: center; gap: var(--space-4); margin-top: var(--space-4); padding-top: var(--space-4); border-top: 1px solid var(--border); }
  .setting-row h3 { margin: 0; }
  .setting-row p { color: var(--text-2); margin: 0.3rem 0 0; font-size: var(--text-sm); }
  .notes-heading { margin: 0.5rem 0 0.2rem; font-size: var(--text-sm); }
  .release-notes { margin: 0; white-space: pre-wrap; overflow-wrap: anywhere; max-height: 12rem; overflow-y: auto; }
  /* A phone: a 9rem label column left the value too narrow for one word. */
  @media (max-width: 40rem) {
    .settings-card :global(dl > div) { grid-template-columns: minmax(0, 2fr) minmax(0, 3fr); }
  }
</style>
