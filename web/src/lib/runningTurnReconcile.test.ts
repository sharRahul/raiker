import { describe, expect, it } from "vitest";
import { reconcileQueued } from "./runningTurn.svelte";

const local = [{ id: 1, text: "a" }, { id: 2, text: "b" }, { id: 3, text: "c" }];

describe("reconciling the follow-up queue after a refused edit", () => {
  it("does not infer that the turn read a removed first item", () => {
    let next = 10;
    const result = reconcileQueued(local, ["b", "c"], () => next++);
    expect(result.map((i) => [i.id, i.state])).toEqual([[2, "queued"], [3, "queued"]]);
  });

  it("shows another window's replacement and does not call a removal read", () => {
    let next = 10;
    const result = reconcileQueued(local, ["a", "B!", "c"], () => next++);
    expect(result).toEqual([
      { id: 1, text: "a", state: "queued" },
      { id: 10, text: "B!", state: "queued" },
      { id: 3, text: "c", state: "queued" },
    ]);
  });

  it("follows the server's order after another window reorders", () => {
    const result = reconcileQueued(local, ["c", "a"], () => 99);
    expect(result.map((i) => i.id)).toEqual([3, 1]);
  });
});
