import { expect, it } from "vitest";
import { centred } from "./keepInView";

it("puts the current item in the middle of the row", () => expect(centred(600, 100, 400, 1200)).toBe(450));
it("stays at the start for the first items", () => expect(centred(20, 100, 400, 1200)).toBe(0));
it("stops at the end for the last item", () => expect(centred(1100, 100, 400, 1200)).toBe(800));
