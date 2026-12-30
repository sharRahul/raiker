import { render } from "@testing-library/svelte";
import { describe, expect, it } from "vitest";
import { existsSync } from "node:fs";
import { resolve } from "node:path";
import ConnectorLogo from "./ConnectorLogo.svelte";

describe("ConnectorLogo", () => {
  it("shows a bundled brand mark, named for the service", () => {
    const { getByRole, container } = render(ConnectorLogo, { id: "github", name: "GitHub" });
    expect(getByRole("img", { name: "GitHub logo" })).toBeTruthy();
    expect(container.querySelector("img")?.getAttribute("src")).toBe("/connector-logos/github.svg");
  });

  it("uses GitHub's mark for the signed-in GitHub account", () => {
    const { container } = render(ConnectorLogo, { id: "github-account", name: "GitHub" });
    expect(container.querySelector("img")?.getAttribute("src")).toBe("/connector-logos/github.svg");
  });

  it("falls back to the initial where no redistributable mark exists", () => {
    const { container } = render(ConnectorLogo, { id: "canva", name: "Canva" });
    expect(container.querySelector("img")).toBeNull();
    expect(container.textContent?.trim()).toBe("C");
  });

  it("shows a mark its company publishes as a picture", () => {
    const { container } = render(ConnectorLogo, { id: "docusign", name: "Docusign" });
    expect(container.querySelector("img")?.getAttribute("src")).toBe("/connector-logos/docusign.png");
  });

  it("every bundled mark is a file the app serves", () => {
    for (const id of ["github", "gmail", "google-calendar", "notion", "linear", "stripe"]) {
      expect(existsSync(resolve(__dirname, `../../../public/connector-logos/${id}.svg`))).toBe(true);
    }
  });
});
