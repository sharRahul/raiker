import { afterEach, describe, expect, it, vi } from "vitest";
import { PHOTO_LONG_EDGE, shrinkPhoto } from "./shrinkPhoto";

const photo = (type = "image/jpeg", bytes = 1000) => new File([new Uint8Array(bytes)], "IMG_1.jpg", { type });

/** A browser that decodes any file as `width` by `height` and writes `bytes` back. */
function browser(width: number, height: number, bytes = 100) {
  const close = vi.fn();
  const decode = vi.fn().mockResolvedValue({ width, height, close });
  vi.stubGlobal("createImageBitmap", decode);
  const drawn: number[][] = [];
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue({
    drawImage: (_image: unknown, ...box: number[]) => drawn.push(box),
  } as never);
  vi.spyOn(HTMLCanvasElement.prototype, "toBlob").mockImplementation((done, type) => done(new Blob([new Uint8Array(bytes)], { type })));
  return { close, decode, drawn };
}

afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); });

describe("a photo before it is sent", () => {
  it("is drawn to fit the long edge, keeping its shape, name and type", async () => {
    const { close, drawn } = browser(4032, 3024);
    const sent = await shrinkPhoto(photo());
    expect(drawn).toEqual([[0, 0, PHOTO_LONG_EDGE, PHOTO_LONG_EDGE * 0.75]]);
    expect([sent.name, sent.type, sent.size]).toEqual(["IMG_1.jpg", "image/jpeg", 100]);
    expect(close).toHaveBeenCalled();
  });

  it("is sent as it is when it already fits", async () => {
    browser(1600, 1200);
    const original = photo();
    expect(await shrinkPhoto(original)).toBe(original);
  });

  it("leaves other pictures alone: a screenshot's small text has to stay readable", async () => {
    const { decode } = browser(5120, 2880);
    const original = photo("image/png");
    expect(await shrinkPhoto(original)).toBe(original);
    expect(decode).not.toHaveBeenCalled();
  });

  it("is sent as it is when the copy is no smaller, or the browser cannot make one", async () => {
    browser(4032, 3024, 5000);
    const original = photo();
    expect(await shrinkPhoto(original)).toBe(original);
    vi.stubGlobal("createImageBitmap", vi.fn().mockRejectedValue(new Error("decode")));
    expect(await shrinkPhoto(original)).toBe(original);
    vi.stubGlobal("createImageBitmap", undefined);
    expect(await shrinkPhoto(original)).toBe(original);
  });
});
