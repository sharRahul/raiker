/**
 * Keep a pop-up inside the window (Svelte action: `use:popoverFit`).
 *
 * A composer pop-up hangs from its own button, so one near the middle of a
 * narrow bar ran past the window's edge. It moves sideways by just enough and
 * grows from under its trigger still. `translate` is separate from the
 * `transform` the opening motion animates. One taller than the space it opens
 * into, as on a phone, is held to that space and scrolls.
 */
const MARGIN = 8;
const MIN_HEIGHT = 120;

/** How far to move a box spanning `left`…`left + width` to fit `room`. */
export function fitShift(left: number, width: number, room: number): number {
  const furthest = room - MARGIN - width;
  // Wider than the window: the left edge wins, so its start can be read.
  return Math.max(MARGIN, Math.min(left, furthest)) - left;
}

/** The tallest a box may be to stay in `room`, or null when it already fits. */
export function fitHeight(top: number, height: number, room: number, floor = MARGIN): number | null {
  // Opening downward, it ends above the window's edge; opening upward, it
  // starts below `floor`: the window's top, or the bar across it. Either way what does not fit scrolls inside it.
  if (top + height > room - MARGIN) return Math.max(MIN_HEIGHT, room - MARGIN - top);
  if (top < floor) return Math.max(MIN_HEIGHT, top + height - floor);
  return null;
}

/** `flip`: a pop-up that opens upward opens downward instead when it would not fit above. */
export function popoverFit(panel: HTMLElement, options: { flip?: boolean; within?: string } = {}) {
  function place() {
    const anchor = panel.offsetParent;
    if (anchor === null) return;
    // Layout sizes, not the drawn box: the opening motion is scaling that.
    const left = anchor.getBoundingClientRect().left + anchor.clientLeft + panel.offsetLeft;
    // Inside a scrolling list narrower or shorter than the page, the list cuts it off.
    const list = options.within ? panel.closest(options.within)?.getBoundingClientRect() : undefined;
    const wide = document.documentElement.clientWidth;
    const shift = Math.round(fitShift(left, panel.offsetWidth, list ? Math.min(wide, list.right + MARGIN) : wide));
    panel.style.maxHeight = "";
    const edge = () => anchor.getBoundingClientRect().top + anchor.clientTop + panel.offsetTop;
    // The top bar is drawn over the page, so what goes behind it is out of sight.
    const bar = panel.closest("main") === null ? null : document.querySelector("header.topbar");
    const floor = MARGIN + (bar === null ? 0 : Math.max(0, bar.getBoundingClientRect().bottom));
    if (options.flip) {
      panel.style.top = panel.style.bottom = "";
      if (edge() < floor) {
        panel.style.bottom = "auto";
        panel.style.top = "calc(100% + 0.5rem)";
      }
    }
    const top = edge();
    // The part an on-screen keyboard leaves, where the browser says.
    const view = window.visualViewport;
    const whole = view ? view.pageTop - window.scrollY + view.height : window.innerHeight;
    const room = list ? Math.min(whole, list.bottom) : whole;
    const tallest = fitHeight(top, panel.offsetHeight, room, floor);
    panel.style.maxHeight = tallest === null ? "" : `${Math.round(tallest)}px`;
    panel.style.overflowY = tallest === null ? "" : "auto";
    // Opened with hardly any room below, it slides up over its own button.
    const lift = Math.round(Math.min(0, room - MARGIN - top - panel.offsetHeight));
    panel.style.translate = shift === 0 && lift === 0 ? "" : `${shift}px ${lift}px`;
  }
  // The page moving under it changes the room it has; its own scrolling does not.
  function onScroll(event: Event) {
    if (event.target instanceof Node && panel.contains(event.target)) return;
    if (event.target === document || (event.target instanceof Node && event.target.contains(panel))) place();
  }
  place();
  window.addEventListener("scroll", onScroll, { capture: true, passive: true });
  window.addEventListener("resize", place);
  window.visualViewport?.addEventListener("resize", place);
  // A neighbour in the bar can change width while this is open (the model's name
  // arriving), which moves the button this hangs from. Absent in unit tests.
  const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(place);
  observer?.observe(panel);
  for (const control of panel.offsetParent?.parentElement?.children ?? []) observer?.observe(control);
  return {
    destroy: () => {
      window.removeEventListener("scroll", onScroll, { capture: true });
      window.removeEventListener("resize", place);
      window.visualViewport?.removeEventListener("resize", place);
      observer?.disconnect();
    },
  };
}
