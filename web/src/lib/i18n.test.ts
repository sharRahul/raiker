import { afterEach, describe, expect, it } from "vitest";
import { registerCatalogue, setLocale, t } from "./i18n.svelte";

afterEach(() => setLocale("en"));

describe("interface text", () => {
  it("translates what a catalogue has and shows English for the rest", () => {
    registerCatalogue("xx", { Home: "Hjem", "{count} open": "{count} åpne" });
    setLocale("xx");
    expect(t("Home")).toBe("Hjem");
    expect(t("{count} open", { count: 3 })).toBe("3 åpne");
    expect(t("Settings")).toBe("Settings");
    expect(document.documentElement.lang).toBe("xx");
  });
  it("stays in English for a language it does not have", () => {
    setLocale("zz");
    expect(t("Home")).toBe("Home");
    expect(document.documentElement.lang).toBe("en");
  });
});
