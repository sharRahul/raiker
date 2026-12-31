import { describe, expect, it } from "vitest";
import type { ModelCapabilityCheck } from "./generated/apiContract";
import { evidenceSummary } from "./modelEvidence";

const tested: ModelCapabilityCheck = {
  profile_id: "p", model: "m", tested: true, reachable: true, chat: true, direct_read: true,
  native_tools: "refused", reason_code: null, evidence: [], advice: [], checked_at: null, verified_at: null,
};

describe("model evidence", () => {
  it("never words a direct read as tool calling", () => {
    expect(evidenceSummary(tested).label).toBe("Direct reads only");
    expect(evidenceSummary({ ...tested, direct_read: null }).label).toBe("Chat only");
    expect(evidenceSummary({ ...tested, native_tools: "verified" }).label).toBe("Tools verified");
  });
  it("says what still works and what to do when the model is off", () => {
    const off = evidenceSummary({ ...tested, reachable: false, native_tools: "verified" });
    expect(off.label).toBe("Not reachable");
    expect(off.detail).toContain("draft and conversations are kept");
    expect(off.action?.href).toBe("#/models");
  });
  it("claims nothing for a model nobody tested", () => {
    expect(evidenceSummary(null).label).toBe("Not tested");
  });
});
