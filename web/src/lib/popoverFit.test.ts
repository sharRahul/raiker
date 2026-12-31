import { expect, it } from "vitest";
import { fitHeight, fitShift } from "./popoverFit";

it("leaves a pop-up that fits where it hangs", () => {
  expect(fitShift(100, 336, 1440)).toBe(0);
});

it("moves one past the right edge back by just enough", () => {
  expect(fitShift(120, 336, 390)).toBe(390 - 8 - 336 - 120);
});

it("moves one past the left edge in, and keeps the start of one that is too wide", () => {
  expect(fitShift(-11, 200, 760)).toBe(19);
  expect(fitShift(40, 500, 390)).toBe(-32);
});

describe("the height a pop-up may take", () => {
  it("is left alone when it fits", () => expect(fitHeight(100, 200, 700)).toBeNull());
  it("ends above the bottom of the window", () => expect(fitHeight(263, 512, 700)).toBe(429));
  it("starts below the top when it opens upward", () => expect(fitHeight(-60, 400, 700)).toBe(332));
  it("starts below the bar across the page", () => expect(fitHeight(40, 400, 700, 64)).toBe(376));
  it("stays tall enough to use", () => expect(fitHeight(650, 300, 700)).toBe(120));
});
