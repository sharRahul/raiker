// SPDX-License-Identifier: Apache-2.0
/**
 * Where the window was, so it opens there again.
 *
 * Stored as a small JSON file in the shell's own user-data directory — window
 * geometry only, never anything from the Raiker workspace. A saved position on
 * a monitor that has since been unplugged is discarded rather than opening the
 * window somewhere the owner cannot see it.
 */
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname } from "node:path";

export interface Rect {
  x: number;
  y: number;
  width: number;
  height: number;
}

export interface WindowState {
  bounds: Partial<Rect> & { width: number; height: number };
  maximized: boolean;
}

export const DEFAULT_STATE: WindowState = { bounds: { width: 1280, height: 820 }, maximized: false };
export const MIN_SIZE = { width: 720, height: 520 };

function isFiniteNumber(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

/** True when at least a usable corner of `bounds` is inside a work area. */
function visibleOn(bounds: Rect, areas: readonly Rect[]): boolean {
  const grip = 48;
  return areas.some(
    (area) =>
      bounds.x + grip <= area.x + area.width &&
      bounds.x + bounds.width - grip >= area.x &&
      bounds.y >= area.y - grip &&
      bounds.y + grip <= area.y + area.height,
  );
}

/** A state that is safe to open with on the current displays. */
export function sanitizeState(raw: unknown, workAreas: readonly Rect[]): WindowState {
  const record = typeof raw === "object" && raw !== null ? raw as Record<string, unknown> : {};
  const bounds = (record.bounds ?? {}) as Record<string, unknown>;
  const validSize = isFiniteNumber(bounds.width) && isFiniteNumber(bounds.height);
  const requestedWidth = validSize ? Number(bounds.width) : DEFAULT_STATE.bounds.width;
  const requestedHeight = validSize ? Number(bounds.height) : DEFAULT_STATE.bounds.height;
  const proposed = validSize && isFiniteNumber(bounds.x) && isFiniteNumber(bounds.y)
    ? { x: Math.round(bounds.x), y: Math.round(bounds.y), width: requestedWidth, height: requestedHeight }
    : null;
  const display = proposed ? workAreas.find((area) => visibleOn(proposed, [area])) : undefined;
  const largest = workAreas.reduce<Rect | undefined>(
    (best, area) => !best || area.width * area.height > best.width * best.height ? area : best,
    undefined,
  );
  const limit = display ?? largest ?? DEFAULT_STATE.bounds;
  const width = Math.round(Math.min(Math.max(requestedWidth, MIN_SIZE.width), limit.width));
  const height = Math.round(Math.min(Math.max(requestedHeight, MIN_SIZE.height), limit.height));
  const maximized = validSize && record.maximized === true;
  if (proposed && display) {
    const placed = { ...proposed, width, height };
    if (visibleOn(placed, [display])) return { bounds: placed, maximized };
  }
  return { bounds: { width, height }, maximized };
}

/**
 * The minimum size Electron may enforce for a window of `bounds`. Sanitised
 * bounds already fit the work area, so a fixed MIN_SIZE larger than a small
 * display would push the window past its edge; the minimum shrinks to fit.
 */
export function minimumSize(bounds: { width: number; height: number }): { width: number; height: number } {
  return {
    width: Math.min(MIN_SIZE.width, Math.round(bounds.width)),
    height: Math.min(MIN_SIZE.height, Math.round(bounds.height)),
  };
}

export function loadState(file: string, workAreas: readonly Rect[]): WindowState {
  try {
    return sanitizeState(JSON.parse(readFileSync(file, "utf-8")), workAreas);
  } catch {
    return sanitizeState(null, workAreas);
  }
}

export function saveState(file: string, state: WindowState): void {
  try {
    mkdirSync(dirname(file), { recursive: true });
    writeFileSync(file, `${JSON.stringify(state)}\n`, "utf-8");
  } catch {
    // Geometry is a convenience. Failing to remember it must never stop a quit.
  }
}
