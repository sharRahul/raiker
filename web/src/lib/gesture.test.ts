import { afterEach, describe, expect, it, vi } from "vitest";
import { Velocity, glide, settle, softClamp, wheelIntent } from "./gesture";

afterEach(() => vi.unstubAllGlobals());

describe("softClamp", () => {
  it("leaves a value in range alone and gives a little, never more than asked, past it", () => {
    expect(softClamp(50, 0, 100, 40)).toBe(50);
    const near = softClamp(110, 0, 100, 40);
    const far = softClamp(5_000, 0, 100, 40);
    expect(near).toBeGreaterThan(100);
    expect(near).toBeLessThan(110);
    expect(far).toBeGreaterThan(near);
    expect(far).toBeLessThan(140);
    expect(softClamp(-10, 0, 100, 40)).toBeCloseTo(100 - near);
  });
});

describe("Velocity", () => {
  it("measures the last moments of a drag, and nothing after a pause", () => {
    const flick = new Velocity();
    for (const at of [0, 20, 40, 60]) flick.add(at * 2, 0, at);
    expect(flick.release(65)).toEqual({ x: 2, y: 0 });
    expect(flick.release(400)).toEqual({ x: 0, y: 0 });
  });
});

describe("glide and settle", () => {
  it("carries a flick on in its own direction and comes to rest", async () => {
    let x = 0;
    let steps = 0;
    glide({ x: 1, y: 0 }, (dx) => { x += dx; steps += 1; });
    await vi.waitFor(() => expect(x).toBeGreaterThan(200), { timeout: 3_000 });
    await new Promise((done) => setTimeout(done, 1_200));
    const after = steps;
    await new Promise((done) => setTimeout(done, 100));
    expect(steps).toBe(after);
    expect(x).toBeLessThanOrEqual(250);
  });

  it("stops the moment it is cancelled", async () => {
    let steps = 0;
    const stop = glide({ x: 2, y: 0 }, () => { steps += 1; });
    await vi.waitFor(() => expect(steps).toBeGreaterThan(0));
    stop();
    const after = steps;
    await new Promise((done) => setTimeout(done, 60));
    expect(steps).toBe(after);
  });

  it("arrives without moving under reduced motion", () => {
    vi.stubGlobal("matchMedia", () => ({ matches: true }));
    const parts: number[] = [];
    settle((part) => parts.push(part));
    expect(parts).toEqual([1]);
    const move = vi.fn();
    glide({ x: 3, y: 0 }, move);
    expect(move).not.toHaveBeenCalled();
  });
});

describe("wheelIntent", () => {
  it("moves on a scroll and zooms on a pinch, with a bounded step", () => {
    expect(wheelIntent(new WheelEvent("wheel", { deltaX: 3, deltaY: 40 }))).toEqual({ dx: -3, dy: -40 });
    const pinch = wheelIntent(new WheelEvent("wheel", { deltaY: -5, ctrlKey: true })) as { zoom: number };
    expect(pinch.zoom).toBeGreaterThan(1);
    const notch = wheelIntent(new WheelEvent("wheel", { deltaY: 400, ctrlKey: true })) as { zoom: number };
    expect(notch.zoom).toBeCloseTo(Math.exp(-0.25));
  });
});
