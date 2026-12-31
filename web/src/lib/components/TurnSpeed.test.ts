import { render, screen, waitFor } from "@testing-library/svelte";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../api";
import type { TurnReceipt } from "../generated/apiContract";
import { duration, speedLine, speedSentence } from "../turnReceipt";
import TurnSpeed from "./TurnSpeed.svelte";

afterEach(() => vi.restoreAllMocks());
const receipt = (duration_ms: number | null, tokens_per_second: number | null) => ({ duration_ms, tokens_per_second }) as TurnReceipt;

describe("time and speed under a finished answer", () => {
  it("shows both, and says them in words for a screen reader", async () => {
    vi.spyOn(api, "turnReceipt").mockResolvedValue(receipt(12_400, 38.2));
    render(TurnSpeed, { sessionId: "s", turnId: "t" });
    expect(await screen.findByText("12.4 s · 38 tok/s")).toBeInTheDocument();
    expect(screen.getByText("Took 12.4 s, without time spent waiting for you. Written at 38 tokens a second.")).toBeInTheDocument();
  });

  it("leaves out what was not measured", () => {
    expect(speedLine(receipt(900, null))).toBe("900 ms");
    expect(speedLine(receipt(null, 7.44))).toBe("7.4 tok/s");
    expect(speedLine(receipt(null, null))).toBeNull();
    expect(speedSentence(receipt(null, null))).toBeNull();
  });

  it("rolls seconds into minutes", () => {
    expect(duration(59_990)).toBe("1 min 0 s");
    expect(duration(119_800)).toBe("2 min 0 s");
  });

  it("shows nothing when the receipt cannot be read", async () => {
    const read = vi.spyOn(api, "turnReceipt").mockRejectedValue(new Error("offline"));
    render(TurnSpeed, { sessionId: "s", turnId: "gone" });
    await waitFor(() => expect(read).toHaveBeenCalled());
    expect(screen.getByTestId("turn-speed")).toHaveTextContent("");
  });
});
