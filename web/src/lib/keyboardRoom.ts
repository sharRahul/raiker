/**
 * Keep the app inside the part of the screen an on-screen keyboard leaves.
 *
 * iPhone and iPad draw the keyboard over the page without making the page
 * shorter, then slide the whole page up to show what is being typed, taking the
 * top bar with it. While a keyboard is up the shell takes the visible height
 * and place instead (`--view-h`, `--view-top`), so nothing needs to slide.
 *
 * A phone on its side is different: the keyboard leaves room for the top bar
 * and one line, and iOS reports far more than that. There the page is marked
 * `data-tight` and the composer becomes that one line, right under the bar
 * (`app.css`), where it shows however tall the keyboard is.
 */
/** Less than this is a browser bar or a hardware keyboard's strip. */
const KEYBOARD = 120;
/** A page this short is a phone on its side. */
const SIDEWAYS = 480;
/** What iOS takes off a sideways page for a keyboard, at the least. */
const SIDEWAYS_KEYBOARD = 40;
/** How long a turned device may still report the view it had before. */
const TURN_SETTLES_MS = 500;

export interface View { height: number; pageTop: number; scale: number }

/** The room left while a keyboard is up, or null when there is none. */
export function roomAbove(view: View, screen: number): { height: number; top: number } | null {
  // Zoomed in by pinching, the view is small for another reason.
  if (view.scale > 1.05 || screen - view.height < KEYBOARD) return null;
  return { height: Math.round(view.height), top: Math.max(0, Math.round(view.pageTop)) };
}

/**
 * The page's own height. Not `innerHeight`: on iPhone and iPad that shrinks
 * with the keyboard, so comparing against it never finds one.
 */
export const pageHeight = () => document.documentElement.clientHeight || window.innerHeight;

const inComposer = () => document.activeElement?.closest?.(".composer") != null
  && document.activeElement.matches("textarea");

export function watchKeyboard(): () => void {
  const view = window.visualViewport;
  if (!view) return () => undefined;
  const root = document.documentElement;
  let height = 0;
  const release = () => {
    root.style.removeProperty("--view-h");
    root.style.removeProperty("--view-top");
    delete root.dataset.keyboard;
    height = 0;
  };
  const fit = () => {
    const screen = pageHeight();
    // Once the line is under the bar iOS gives the height back with the
    // keyboard still up, so only leaving the box ends it.
    const tight = screen < SIDEWAYS && view.scale <= 1.05 && inComposer()
      && ("tight" in root.dataset || screen - view.height >= SIDEWAYS_KEYBOARD);
    if (tight) {
      root.dataset.tight = "";
      release();
      if (view.pageTop > 0) window.scrollTo(0, 0);
      return;
    }
    delete root.dataset.tight;
    const room = roomAbove(view, screen);
    if (room === null) return release();
    root.style.setProperty("--view-h", `${room.height}px`);
    root.style.setProperty("--view-top", `${room.top}px`);
    // Kept until the keyboard goes, not until the box loses focus: a tap on Send
    // takes the focus first, and the button must still be where it was.
    if (inComposer()) root.dataset.keyboard = "composer";
    if (room.height === height) return;
    height = room.height;
    // The field may now be below the shorter page: its own scroller brings it back.
    document.activeElement?.scrollIntoView?.({ block: "nearest" });
    // It fits now, so undo the slide; what is fixed to the window is right again.
    if (room.top > 0) window.scrollTo(0, 0);
  };
  const left = () => { if ("tight" in root.dataset) setTimeout(fit, 0); };
  // While it turns, an iPad gives the page its new height before the view, which
  // looks like a keyboard. No event follows, so the room is measured again.
  let settling: ReturnType<typeof setTimeout> | undefined;
  const resized = () => {
    clearTimeout(settling);
    settling = setTimeout(fit, TURN_SETTLES_MS);
  };
  // Turned with its keyboard up, a phone reports the old room and leaves the
  // page slid. The keyboard goes; what was typed stays.
  const turned = () => {
    if (Math.min(window.screen.width, window.screen.height) >= SIDEWAYS) return;
    if (document.activeElement?.matches("input, textarea")) (document.activeElement as HTMLElement).blur();
  };
  view.addEventListener("resize", fit);
  view.addEventListener("scroll", fit);
  document.addEventListener("focusout", left);
  window.addEventListener("orientationchange", turned);
  window.addEventListener("resize", resized);
  return () => {
    clearTimeout(settling);
    window.removeEventListener("resize", resized);
    view.removeEventListener("resize", fit);
    view.removeEventListener("scroll", fit);
    document.removeEventListener("focusout", left);
    window.removeEventListener("orientationchange", turned);
  };
}

/**
 * Put the on-screen keyboard away once a message is sent, so the answer has the
 * screen. With a hardware keyboard nothing is covered, and the box keeps focus.
 */
export function dropKeyboard(): void {
  const root = document.documentElement;
  if (root.style.getPropertyValue("--view-h") === "" && !("tight" in root.dataset)) return;
  if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
}
