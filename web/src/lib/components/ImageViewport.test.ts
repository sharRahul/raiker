import { fireEvent, render, screen } from "@testing-library/svelte";
import { beforeEach, describe, expect, it, vi } from "vitest";
import ImageViewport from "./ImageViewport.svelte";

const pointer = (type: string, x: number, y = 100) =>
  Object.assign(new MouseEvent(type, { bubbles: true, cancelable: true, button: 0, clientX: x, clientY: y }), { pointerId: 1 });
const offset = (img: HTMLElement) => Number(/translate\((-?[\d.]+)px/.exec(img.getAttribute("style") ?? "")?.[1]);

describe("ImageViewport", () => {
  beforeEach(() => {
    Element.prototype.setPointerCapture = () => {};
    Element.prototype.releasePointerCapture = () => {};
    vi.spyOn(Element.prototype, "getBoundingClientRect").mockReturnValue({ left: 0, top: 0, width: 400, height: 300 } as DOMRect);
  });

  async function zoomed() {
    render(ImageViewport, { src: "blob:x", alt: "A chart" });
    await fireEvent.click(screen.getByRole("button", { name: /Zoom in/ }));
    return { frame: screen.getByRole("application"), img: screen.getByRole("img") };
  }

  it("follows the pointer without easing, and eases a button step", async () => {
    const { frame, img } = await zoomed();
    expect(frame).not.toHaveClass("direct");
    await fireEvent(frame, pointer("pointerdown", 100));
    await fireEvent(frame, pointer("pointermove", 130));
    expect(frame).toHaveClass("direct");
    expect(offset(img)).toBe(30);
    await fireEvent(frame, pointer("pointercancel", 130));
    await fireEvent(frame, pointer("pointermove", 180));
    expect(offset(img)).toBe(30);
    await fireEvent.click(screen.getByRole("button", { name: /Zoom in/ }));
    expect(frame).not.toHaveClass("direct");
  });

  it("gives a little past the edge and settles back", async () => {
    const { frame, img } = await zoomed();
    await fireEvent(frame, pointer("pointerdown", 0));
    await fireEvent(frame, pointer("pointermove", 200));
    expect(offset(img)).toBeGreaterThan(50);
    expect(offset(img)).toBeLessThan(130);
    await fireEvent(frame, pointer("pointerup", 200));
    await vi.waitFor(() => expect(offset(img)).toBe(50));
  });

  it("zooms on a pinch, moves on a scroll, and hands the scroll on at the edge", async () => {
    const { frame, img } = await zoomed();
    const wheel = (init: WheelEventInit) => new WheelEvent("wheel", { bubbles: true, cancelable: true, clientX: 200, clientY: 150, ...init });
    await fireEvent(frame, wheel({ deltaY: -10, ctrlKey: true }));
    expect(img.getAttribute("style")).toMatch(/scale\(1\.38/);
    const scroll = wheel({ deltaX: -20 });
    await fireEvent(frame, scroll);
    expect(offset(img)).toBe(20);
    expect(scroll.defaultPrevented).toBe(true);
    await fireEvent(frame, wheel({ deltaX: -900 }));
    const past = wheel({ deltaX: -50 });
    await fireEvent(frame, past);
    expect(past.defaultPrevented).toBe(false);
  });
});
