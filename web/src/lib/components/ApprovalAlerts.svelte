<script lang="ts">
  /**
   * Desktop alerts for decisions waiting while Raiker's window is not on
   * screen. It draws nothing.
   *
   * It replaces the floating "Approval needed" card, which repeated in a
   * corner what the conversation's own card already showed, and showed other
   * conversations' decisions in the same words, so it read as a duplicate
   * (owner's decision 2026-12-20). Decisions live where they arose: the
   * card in the conversation, the bell, and Approvals.
   *
   * What it keeps is the one thing none of those can do (BUG-255): reach a
   * window that is hidden. Each approval is announced once; quiet hours hold
   * them, and a visible window announces nothing.
   */
  import { onDestroy } from "svelte";
  import { api, hasToken } from "../api";
  import type { ApprovalView } from "../apiTypes";
  import { capabilityLabel } from "../capabilityModel";
  import { decisionsInterrupt, watchDelivery } from "../deliveryPolicy.svelte";
  import { raikerIsHidden, raiseDesktopNotice } from "../desktopNotice";
  import { humanize } from "../format";
  import { publishPendingApprovals } from "../pendingApprovals.svelte";

  /** How often pending approvals are re-read while the tab is visible. */
  const POLL_MS = 5000;
  /** And while it is not: slower rather than off (BUG-255). */
  const HIDDEN_POLL_MS = 30000;

  $effect(() => watchDelivery());

  let timer: ReturnType<typeof setTimeout> | null = null;
  const announced = new Set<string>();

  function announce(items: ApprovalView[]) {
    if (!decisionsInterrupt() || !raikerIsHidden()) {
      // Quiet hours, or the owner can see Raiker: record them as announced so
      // hiding the window afterwards does not alert about them.
      for (const item of items) announced.add(item.approval_id);
      return;
    }
    const fresh = items.filter((item) => !announced.has(item.approval_id));
    if (fresh.length === 0) return;
    for (const item of fresh) announced.add(item.approval_id);
    const first = fresh[0];
    raiseDesktopNotice({
      title: "Raiker needs a decision",
      body:
        fresh.length === 1
          ? `${humanize(first.tool_name)} — ${capabilityLabel(first.capability)}`
          : `${humanize(first.tool_name)} and ${fresh.length - 1} more are waiting.`,
      // One subject, one banner: a newer one replaces the last.
      tag: "raiker-approval",
      route: "#/approvals",
    });
  }

  async function poll() {
    if (!hasToken()) return;
    try {
      const waiting = (await api.approvals("pending")).filter((item) => !item.is_expired);
      publishPendingApprovals(waiting);
      announce(waiting);
    } catch {
      // The next tick tries again.
    }
  }

  function schedule() {
    if (timer !== null) clearTimeout(timer);
    timer = setTimeout(async () => {
      await poll();
      schedule();
    }, raikerIsHidden() ? HIDDEN_POLL_MS : POLL_MS);
  }

  $effect(() => {
    void poll();
    schedule();
  });

  function onVisibility() {
    void poll();
    schedule();
  }
  if (typeof document !== "undefined") document.addEventListener("visibilitychange", onVisibility);

  onDestroy(() => {
    if (timer !== null) clearTimeout(timer);
    if (typeof document !== "undefined") document.removeEventListener("visibilitychange", onVisibility);
  });
</script>
