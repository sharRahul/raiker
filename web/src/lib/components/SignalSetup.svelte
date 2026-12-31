<!--
  Linking Signal: the owner scans a code with their phone, as they would for
  Signal on a computer, and Raiker runs signal-cli from then on.

  The code is a one-time device link. It is asked for by hand, drawn from what
  the host returns, and gone from the page as soon as it is used or withdrawn.
-->
<script lang="ts">
  import { onMount } from "svelte";
  import { api, ApiError } from "../api";
  import type { SignalSetup } from "../apiTypes";
  import { testReason } from "../channelSetup";
  import { failure } from "../errorCopy";

  const NUMBER_NAME = "RAIKER_SIGNAL_ACCOUNT";
  let { onchanged }: { onchanged: () => void | Promise<void> } = $props();

  let setup = $state<SignalSetup | null>(null);
  let busy = $state(false);
  let error = $state<string | null>(null);
  let timer: ReturnType<typeof setTimeout> | undefined;
  let gone = false;

  /** The dark runs of each row as one path, inside the four-square margin a scanner needs. */
  function draw(rows: number[][]): string {
    let path = "";
    rows.forEach((lengths, y) => {
      let x = 4;
      lengths.forEach((length, at) => {
        if (at % 2 === 0 && length > 0) path += `M${x} ${y + 4}h${length}v1h-${length}z`;
        x += length;
      });
    });
    return path;
  }
  const squares = $derived(draw(setup?.code ?? []));
  const span = $derived((setup?.code?.length ?? 0) + 8);

  function show(next: SignalSetup) {
    const linkedNow = Boolean(next.number) && setup !== null && !setup.number;
    setup = next;
    clearTimeout(timer);
    const settling = next.link_state === "starting" || next.link_state === "scan" || next.running === false;
    if (settling && !gone) timer = setTimeout(() => void read(), 1500);
    if (linkedNow) void onchanged();
  }

  async function read() {
    try {
      const next = await api.signalSetup();
      if (!gone) show(next);
    } catch (caught) {
      if (!gone) error = failure("Signal setup could not be read", "Nothing was changed.", "Check again.", caught);
    }
  }

  async function act(work: () => Promise<unknown>, failed: string) {
    busy = true;
    error = null;
    try {
      await work();
      await read();
    } catch (caught) {
      const reason = caught instanceof ApiError ? caught.reasonCode : null;
      error = reason?.startsWith("signal_") ? `${failed}: ${testReason(reason)}.` : failure(failed, "Signal may have changed.", "Check again.", caught);
    } finally {
      busy = false;
    }
  }

  const link = () => act(() => api.linkSignal(), "Signal could not be linked");
  const cancel = () => act(() => api.cancelSignalLink(), "The code could not be withdrawn");
  const adopt = (number: string) =>
    act(() => api.setChannelSecret("channel.signal", NUMBER_NAME, number), "That number could not be used");
  const remove = () =>
    act(async () => {
      await api.removeChannelSecret("channel.signal", NUMBER_NAME);
      await onchanged();
    }, "Signal could not be removed");

  onMount(() => {
    void read();
    return () => {
      gone = true;
      clearTimeout(timer);
    };
  });
</script>

<div class="signal" data-testid="signal-setup">
  {#if error}<div class="notice notice-danger" role="alert">{error}</div>{/if}
  {#if setup === null}
    {#if !error}<p class="note" role="status">Checking Signal on this computer…</p>{/if}
  {:else if setup.source === "environment"}
    <p class="note">The number is read from this host's environment, so you run signal-cli yourself. Change it there.</p>
  {:else if setup.number}
    <p class="linked">Linked as <strong>{setup.number}</strong></p>
    <p class="note" role="status">
      {setup.running === null
        ? "RAIKER_SIGNAL_HTTP_URL is set, so you run signal-cli yourself."
        : setup.running
          ? "signal-cli is running."
          : "signal-cli is starting. If this stays, Raiker says why above."}
    </p>
    <p class="note">
      To write to Raiker from this same number, add it to the allowed senders and use Note to Self in Signal.
    </p>
    <div class="row">
      <button type="button" class="btn btn-sm" disabled={busy} onclick={() => void remove()}>Stop using this number</button>
    </div>
    <p class="note">To unlink fully, also remove Raiker on your phone: Signal, Settings, Linked devices.</p>
  {:else if !setup.installed}
    <p class="note">
      Signal needs signal-cli on this computer. With Homebrew, run this in a terminal, then check again.
    </p>
    <code class="command">brew install signal-cli</code>
    <div class="row">
      <button type="button" class="btn btn-sm" disabled={busy} onclick={() => void act(read, "Signal setup could not be read")}>Check again</button>
      <a href="https://github.com/AsamK/signal-cli#installation" target="_blank" rel="noopener noreferrer">Other ways to install</a>
    </div>
  {:else if setup.link_state === "starting" || setup.link_state === "scan"}
    {#if setup.code}
      <div class="scan">
        <svg viewBox={`0 0 ${span} ${span}`} role="img" aria-label="Signal linking code" shape-rendering="crispEdges">
          <rect width={span} height={span} fill="#fff" />
          <path d={squares} fill="#000" />
        </svg>
        <ol>
          <li>Open Signal on your phone.</li>
          <li>Go to Settings, then Linked devices, and choose to link a new device.</li>
          <li>Scan this code and confirm. It works for five minutes.</li>
        </ol>
      </div>
    {:else}
      <p class="note" role="status">Asking Signal for a code…</p>
    {/if}
    <div class="row"><button type="button" class="btn btn-sm" disabled={busy} onclick={() => void cancel()}>Cancel</button></div>
  {:else}
    {#if setup.link_state === "failed" && !error}
      <div class="notice notice-danger" role="alert">Signal was not linked: {testReason(setup.link_reason_code)}.</div>
    {/if}
    <div class="row">
      <button type="button" class="btn btn-sm btn-primary" disabled={busy} onclick={() => void link()}>Link Signal</button>
      {#each setup.found_numbers as number (number)}
        <button type="button" class="btn btn-sm" disabled={busy} onclick={() => void adopt(number)}>Use {number}</button>
      {/each}
    </div>
    <p class="note">
      Raiker joins your account as a linked device, so signal-cli can read and send all your Signal
      messages. Raiker reads only the senders you allow. While it runs, other programs on this
      computer could use it too.
    </p>
  {/if}
</div>

<style>
  .signal { display: grid; gap: var(--space-2); }
  .row { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-2); }
  .note, .linked { margin: 0; }
  .note { color: var(--text-3); font-size: var(--text-sm); }
  .command { justify-self: start; padding: var(--space-1) var(--space-2); border: 1px solid var(--border); border-radius: var(--r-sm); user-select: all; }
  .scan { display: flex; flex-wrap: wrap; gap: var(--space-4); align-items: center; }
  /* A scanner needs dark on light, so this keeps its colours in dark mode. */
  .scan svg { width: 13rem; height: 13rem; border-radius: var(--r-sm); }
  .scan ol { flex: 1 1 14rem; margin: 0; padding-left: 1.2rem; display: grid; gap: var(--space-2); }
</style>
