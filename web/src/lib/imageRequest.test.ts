import { describe, expect, it } from "vitest";
import { readImageRequest, sizeForShape } from "./imageRequest";

const read = (text: string) => readImageRequest(text, 4);

describe("what an image prompt asks for", () => {
  it.each([
    ["A wide poster of a harbour", "landscape"],
    ["a lighthouse, widescreen movie poster", "landscape"],
    ["a fox in landscape format", "landscape"],
    ["a mountain at dawn, 16:9", "landscape"],
    ["A tall film poster", "portrait"],
    ["a phone wallpaper of the sea", "portrait"],
    ["a cat, portrait orientation", "portrait"],
    ["a square logo", "square"],
    ["a wide river at dusk", null],
    ["a tall man in a hat", null],
    ["a portrait of a woman", null],
    ["a harbour", null],
  ])("reads the shape of %j as %s", (text, shape) => expect(read(text).shape).toBe(shape));

  it.each([
    ["three versions of a red kite", 3, "a red kite"],
    ["A red kite, three versions", 3, "A red kite"],
    ["Give me 2 images of a red kite", 2, "Give me a red kite"],
    ["a red kite in a few different variations.", 3, "a red kite"],
    ["ten options for a logo", 4, "a logo"],
    ["three cats on a wall", 1, "three cats on a wall"],
    ["a wall with 3 pictures", 1, "a wall with 3 pictures"],
    ["one image of a kite", 1, "one image of a kite"],
    ["three versions", 3, "three versions"],
  ])("reads %j as %i", (text, count, prompt) => expect(read(text)).toMatchObject({ count, prompt }));

  it("picks an offered size of that shape, and otherwise keeps the size in use", () => {
    const sizes = ["1024x1024", "1536x1024", "1024x1536"];
    expect(sizeForShape("landscape", sizes, "1024x1024")).toBe("1536x1024");
    expect(sizeForShape("portrait", sizes, "1024x1024")).toBe("1024x1536");
    expect(sizeForShape(null, sizes, "1536x1024")).toBe("1536x1024");
    expect(sizeForShape("portrait", ["1024x1024"], "1024x1024")).toBe("1024x1024");
  });
});
