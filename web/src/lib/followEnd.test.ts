import { describe, expect, it } from "vitest";
import { FollowEnd } from "./followEnd.svelte";

const scrolled = (follow: FollowEnd, scrollTop: number, scrollHeight: number, clientHeight = 400) =>
  follow.onscroll({ currentTarget: { scrollTop, scrollHeight, clientHeight } } as unknown as Event);

describe("FollowEnd", () => {
  it("keeps following when the answer grows or the window shrinks, and stops when the reader scrolls up", () => {
    const follow = new FollowEnd();
    scrolled(follow, 600, 1000);
    scrolled(follow, 600, 1400);
    expect(follow.following).toBe(true);
    scrolled(follow, 600, 1400, 300);
    expect(follow.following).toBe(true);
    scrolled(follow, 500, 1400);
    expect(follow.following).toBe(false);
    scrolled(follow, 1000, 1400);
    expect(follow.following).toBe(true);
  });

  it("does not take a transcript getting shorter for the reader scrolling", () => {
    const follow = new FollowEnd();
    scrolled(follow, 1000, 1400);
    scrolled(follow, 600, 1200);
    expect(follow.following).toBe(true);
  });
});
