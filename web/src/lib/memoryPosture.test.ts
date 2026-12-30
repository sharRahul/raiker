import { describe, expect, it } from "vitest";
import { memoryWritePosture } from "./memoryPosture";

describe("memory writing permissions", () => {
  it("distinguishes memory tools from lessons kept by the memory controls", () => {
    const posture = memoryWritePosture([{
      capability: "memory_write_execution", state: "disabled", decision_mode: "ask",
    }]);
    expect(posture.headline).toContain("Memory tools are off");
    expect(posture.headline).toContain("lessons");
    expect(posture.headline).not.toContain("cannot propose memories");
  });

  it("follows Ask before remembering when Memory store is on Ask", () => {
    const gates = [{ capability: "memory_write_execution", state: "enabled_runtime", decision_mode: "ask" }];
    expect(memoryWritePosture(gates, true).headline).toContain("nothing is stored until you approve it");
    const keeps = memoryWritePosture(gates, false).headline;
    expect(keeps).toContain("keeps everyday facts");
    expect(keeps).toContain("Undo");
    expect(keeps).not.toContain("nothing is stored");
    // Unread: promise neither.
    const unread = memoryWritePosture(gates).headline;
    expect(unread).toContain("Ask before remembering decides");
  });
});
