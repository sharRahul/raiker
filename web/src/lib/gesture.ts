/**
 * The feel of a drag, in one place: a soft edge instead of a hard stop, a
 * short glide after a flick, and a settle back into range. Every one runs from
 * where the thing is now and can be cancelled, so a new press always wins.
 */

/** True when the system asks for less motion: a glide or settle just arrives. */
function stillness(): boolean {
  return typeof window.matchMedia === "function" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

/** `value`, held between the bounds but giving a little past them (at most `give`). */
export function softClamp(value: number, min: number, max: number, give: number): number {
  const held = Math.min(max, Math.max(min, value));
  const over = value - held;
  if (over === 0 || give <= 0) return held;
  return held + (over * give * 0.55) / (give + 0.55 * Math.abs(over));
}

/** How fast the pointer was moving when it let go, in px per ms. */
export class Velocity {
  private samples: { x: number; y: number; at: number }[] = [];

  add(x: number, y: number, at = performance.now()) {
    this.samples = [...this.samples.filter((sample) => at - sample.at <= 80), { x, y, at }];
  }

  release(at = performance.now()): { x: number; y: number } {
    const recent = this.samples.filter((sample) => at - sample.at <= 80);
    const first = recent[0];
    const last = recent[recent.length - 1];
    if (first === undefined || last.at - first.at < 8) return { x: 0, y: 0 };
    const time = last.at - first.at;
    return { x: (last.x - first.x) / time, y: (last.y - first.y) / time };
  }
}

type Cancel = () => void;

function frames(step: (elapsed: number, sinceLast: number) => boolean): Cancel {
  let frame = 0;
  const start = performance.now();
  let last = start;
  const run = () => {
    const now = performance.now();
    const more = step(now - start, Math.min(40, now - last));
    last = now;
    if (more) frame = requestAnimationFrame(run);
  };
  frame = requestAnimationFrame(run);
  return () => cancelAnimationFrame(frame);
}

/** Share of the speed kept each millisecond: a flick travels about a quarter second. */
const DECAY = 0.996;
const SLOWEST = 0.02;

/** Carry a released drag on, slowing down. `move` returns false to stop early. */
export function glide(velocity: { x: number; y: number }, move: (dx: number, dy: number) => boolean | void): Cancel {
  let { x, y } = velocity;
  if (Math.hypot(x, y) < 0.1 || stillness()) return () => {};
  return frames((_elapsed, time) => {
    const keep = DECAY ** time;
    const travelled = (keep - 1) / Math.log(DECAY);
    if (move(x * travelled, y * travelled) === false) return false;
    x *= keep;
    y *= keep;
    return Math.hypot(x, y) >= SLOWEST;
  });
}

/** Run 0 → 1 without overshoot, for bringing something back into range. */
export function settle(move: (progress: number) => void): Cancel {
  if (stillness()) {
    move(1);
    return () => {};
  }
  return frames((elapsed) => {
    const phase = (elapsed / 1000) * 24;
    const left = (1 + phase) * Math.exp(-phase);
    move(left < 0.004 ? 1 : 1 - left);
    return left >= 0.004;
  });
}

/**
 * What a wheel event asks for. A trackpad pinch arrives as a wheel with Ctrl
 * held; Ctrl or Command with a mouse wheel means the same. Anything else moves.
 */
export function wheelIntent(event: WheelEvent): { zoom: number } | { dx: number; dy: number } {
  const unit = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? 400 : 1;
  if (event.ctrlKey || event.metaKey) {
    const step = Math.max(-25, Math.min(25, event.deltaY * unit));
    return { zoom: Math.exp(-step * 0.01) };
  }
  return { dx: -event.deltaX * unit, dy: -event.deltaY * unit };
}
