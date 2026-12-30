import { fireEvent, render, screen, waitFor } from "@testing-library/svelte";
import { describe, expect, it, vi } from "vitest";
import type { AttachmentStore } from "../composerAttachments.svelte";
import ComposerAttachPanel from "./ComposerAttachPanel.svelte";

function open(error: string | null, added = true) {
  const onclose = vi.fn();
  const store = {
    items: [],
    uploading: false,
    full: false,
    error,
    acceptPicked: vi.fn(async () => undefined),
    addPath: vi.fn(() => added),
  } as unknown as AttachmentStore;
  render(ComposerAttachPanel, { store, onclose });
  return { store, onclose };
}
const png = () => new File(["x"], "a.png", { type: "image/png" });

describe("the attach panel", () => {
  it("closes once the picture is in", async () => {
    const { onclose } = open(null);
    await fireEvent.change(screen.getByLabelText("Upload image"), { target: { files: [png()] } });
    await waitFor(() => expect(onclose).toHaveBeenCalledOnce());
  });

  it("stays open when the file was refused", async () => {
    const { store, onclose } = open("That file is too large.");
    await fireEvent.change(screen.getByLabelText("Upload image"), { target: { files: [png()] } });
    await waitFor(() => expect(store.acceptPicked).toHaveBeenCalled());
    expect(onclose).not.toHaveBeenCalled();
  });

  it.each([[true, 1], [false, 0]])("closes after a path only when it was added (%s)", async (added, times) => {
    const { onclose } = open(null, added);
    await fireEvent.input(screen.getByLabelText("Attachment path"), { target: { value: "notes.md" } });
    await fireEvent.click(screen.getByRole("button", { name: "Attach" }));
    expect(onclose).toHaveBeenCalledTimes(times);
  });
});
