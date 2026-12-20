import { describe, expect, it } from "vitest";
import type { CapabilityGate } from "./apiTypes";
import { neededPermission } from "./neededPermission";

const gate = (capability: string, on: boolean) => ({ capability, runtime_enabled: on, enforced_enabled: on }) as unknown as CapabilityGate;

describe("neededPermission (item 11)", () => {
  it("names a switched-off permission the message needs", () => {
    const gates = [gate("shell_execution", false), gate("file_write_execution", true)];
    expect(neededPermission("Please run the tests with npm test", gates)).toBe("shell_execution");
    expect(neededPermission("Create a file called notes.md", gates)).toBeNull();
  });
  it("says nothing for plain questions or unread gates", () => {
    expect(neededPermission("What is a monad?", [gate("shell_execution", false)])).toBeNull();
    expect(neededPermission("run npm test", null)).toBeNull();
  });
});
