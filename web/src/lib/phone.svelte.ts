/**
 * Two separate questions about where Raiker is open, kept apart on purpose.
 *
 * `isPhone()` is about room: a phone held upright, whichever machine it is.
 * `onAnotherDevice()` is about reach: a page not opened on the computer Raiker
 * runs on, whatever its size. A narrow window on that computer is the first and
 * not the second; a laptop elsewhere is the second and not the first.
 */
import { createSubscriber } from "svelte/reactivity";
import { isRemoteHost } from "./remoteAccess";

/** The same width the shell's phone styles use. */
export const PHONE_QUERY = "(max-width: 40rem)";

function query(): MediaQueryList | null {
  return typeof window !== "undefined" && typeof window.matchMedia === "function"
    ? window.matchMedia(PHONE_QUERY)
    : null;
}

const subscribe = createSubscriber((update) => {
  const watched = query();
  watched?.addEventListener?.("change", update);
  return () => watched?.removeEventListener?.("change", update);
});

/** Reactive where it is read inside a component or an effect. */
export function isPhone(): boolean {
  subscribe();
  return query()?.matches ?? false;
}

/** A finger is the main pointer, whatever the screen's width. */
export function byTouch(): boolean {
  return typeof window.matchMedia === "function" && window.matchMedia("(pointer: coarse)").matches === true;
}

/** What the server refuses from another device should not be offered there. */
export function onAnotherDevice(): boolean {
  return isRemoteHost(typeof window === "undefined" ? "" : window.location.hostname);
}
