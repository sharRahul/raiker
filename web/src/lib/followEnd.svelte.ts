import { tick } from "svelte";

/** How close to the end still counts as being at it. */
const SLACK_PX = 48;
/** The buttons, receipt and sources under an answer arrive just after it ends. */
const SETTLE_MS = 1500;

/**
 * Keeps a transcript at its end while an answer is written, unless the reader
 * scrolls up to read (QUI-C08). Shared by Chat and Build.
 *
 * Only an upward scroll stops it. "Not at the end" is not enough: the answer
 * growing, a header wrapping or Thinking folding all move the end away without
 * anyone scrolling, and each used to leave the finished answer below the fold.
 */
export class FollowEnd {
  following = $state(true);
  #element: HTMLElement | undefined;
  #top = 0;
  #height = 0;
  #live = false;
  #until = 0;

  /** The reader, the browser or this class scrolled the transcript. */
  onscroll = (event: Event) => {
    const el = event.currentTarget as HTMLElement;
    const { scrollTop: top, scrollHeight, clientHeight } = el;
    if (scrollHeight - top - clientHeight <= SLACK_PX) this.following = true;
    // A transcript that got shorter moves the reader up by itself.
    else if (top < this.#top - 1 && scrollHeight >= this.#height) this.following = false;
    this.#top = top;
    this.#height = scrollHeight;
  };

  /** Stop following, because something else chose where to look. */
  release() {
    this.following = false;
  }

  async toEnd(force = false) {
    if (!force && !this.following) return;
    // Opening a conversation draws its chips and sources a moment later.
    if (force) this.#until = Date.now() + SETTLE_MS;
    this.following = true;
    await tick();
    this.#pin();
  }

  #pin() {
    const el = this.#element;
    // Guarded: jsdom has no scrollTo implementation.
    if (typeof el?.scrollTo !== "function") return;
    el.scrollTo({ top: el.scrollHeight });
  }

  /** Whether an answer is being written right now. */
  set live(value: boolean) {
    if (this.#live && !value) this.#until = Date.now() + SETTLE_MS;
    this.#live = value;
  }

  /** Watches the transcript and its turns for growth. */
  attach = (el: HTMLElement) => {
    this.#element = el;
    if (typeof ResizeObserver === "undefined") return;
    const sizes = new ResizeObserver(() => {
      if (this.following && (this.#live || Date.now() < this.#until)) this.#pin();
    });
    const watch = () => {
      for (const child of el.children) sizes.observe(child);
    };
    sizes.observe(el);
    watch();
    const turns = new MutationObserver(watch);
    turns.observe(el, { childList: true });
    return () => {
      sizes.disconnect();
      turns.disconnect();
    };
  };
}
