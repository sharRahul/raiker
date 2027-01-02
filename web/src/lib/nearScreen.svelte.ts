import type { Attachment } from "svelte/attachments";

/** How far outside the screen something counts as near it. */
const MARGIN = "800px";

/**
 * Whether an element has come near the screen yet. A long conversation has a
 * record to read for every past turn; each is asked for as its turn comes near,
 * not all of them when the conversation opens. Once near, it stays near.
 */
export function nearScreen(): { readonly near: boolean; watch: Attachment<HTMLElement> } {
  let near = $state(typeof IntersectionObserver === "undefined");
  return {
    get near() { return near; },
    watch(element) {
      if (near) return;
      // `rootMargin` stops at the edge of a scrolling panel, which is where a
      // transcript is; `scrollMargin` reaches past it. A browser without it
      // reads the record as the turn scrolls in.
      const observer = new IntersectionObserver((entries) => {
        if (entries.some((entry) => entry.isIntersecting)) near = true;
      }, { rootMargin: MARGIN, scrollMargin: MARGIN } as IntersectionObserverInit);
      observer.observe(element);
      return () => observer.disconnect();
    },
  };
}
