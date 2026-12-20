/**
 * Decisions a page is already showing in its own body (BUG-317).
 *
 * Build lists a turn's pending approvals in its **Waiting on you** card, with
 * the diff and Accept/Deny beside it. The shell's approval card appeared at the
 * same moment, anchored bottom-right over the end of that card, offering the
 * same decision a second time. A page that shows a decision inline marks it
 * with {@link shownInline}; the approval card leaves it alone *while it is on
 * screen*. Chat and Build stay mounted, hidden, when the owner moves to another
 * route, so a mark alone would hide the card everywhere; visibility is read
 * from the element itself.
 */
// Element references, not state: `inlineDecisions.version` is what readers track.
// eslint-disable-next-line svelte/prefer-svelte-reactivity
const nodes = new Map<string, Set<HTMLElement>>();

/** Bumped when a mark is added or removed, so readers re-evaluate. */
export const inlineDecisions = $state<{ version: number }>({ version: 0 });

/** True when an element marking this decision is on screen now. */
export function shownInlineNow(approvalId: string): boolean {
  for (const node of nodes.get(approvalId) ?? []) {
    if (node.isConnected && node.getClientRects().length > 0) return true;
  }
  return false;
}

/**
 * True when the page is showing any decision of its own. The floating card
 * steps back then: a decision from another conversation, looking just like
 * the one in front of the owner, read as a duplicate (found live 2026-12-20).
 * The others wait in the bell and in Approvals, and the card returns once the
 * page's own decision is gone.
 */
export function anyShownInlineNow(): boolean {
  for (const id of nodes.keys()) if (shownInlineNow(id)) return true;
  return false;
}

function add(id: string, node: HTMLElement) {
  // eslint-disable-next-line svelte/prefer-svelte-reactivity
  const set = nodes.get(id) ?? new Set<HTMLElement>();
  set.add(node);
  nodes.set(id, set);
  inlineDecisions.version += 1;
}

function remove(id: string, node: HTMLElement) {
  const set = nodes.get(id);
  if (!set) return;
  set.delete(node);
  if (set.size === 0) nodes.delete(id);
  inlineDecisions.version += 1;
}

/**
 * A mark registers when its element mounts, which can be before it is laid
 * out (inside a message still rendering, or a page shown a moment later). The
 * card read "not on screen" then and never asked again, so the floating card
 * repeated a decision the page was showing (found live 2026-12-20). Watching
 * the element's size and visibility re-asks whenever that changes.
 */
function watch(node: HTMLElement): () => void {
  const bump = () => {
    inlineDecisions.version += 1;
  };
  const stops: Array<() => void> = [];
  if (typeof ResizeObserver !== "undefined") {
    const resize = new ResizeObserver(bump);
    resize.observe(node);
    stops.push(() => resize.disconnect());
  }
  if (typeof IntersectionObserver !== "undefined") {
    const seen = new IntersectionObserver(bump);
    seen.observe(node);
    stops.push(() => seen.disconnect());
  }
  // One more look after the first frame, for browsers with neither observer.
  const frame = typeof requestAnimationFrame !== "undefined" ? requestAnimationFrame(bump) : null;
  stops.push(() => {
    if (frame !== null && typeof cancelAnimationFrame !== "undefined") cancelAnimationFrame(frame);
  });
  return () => stops.forEach((stop) => stop());
}

/** Svelte action: `use:shownInline={approvalId}` on the element showing it. */
export function shownInline(node: HTMLElement, approvalId: string) {
  let current = approvalId;
  add(current, node);
  const unwatch = watch(node);
  return {
    update(next: string) {
      remove(current, node);
      current = next;
      add(current, node);
    },
    destroy() {
      unwatch();
      remove(current, node);
    },
  };
}

/** Test seam: forget every mark. */
export function resetInlineDecisions(): void {
  nodes.clear();
  inlineDecisions.version += 1;
}
