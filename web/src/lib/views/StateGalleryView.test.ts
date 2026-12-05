import { fireEvent, render, screen } from "@testing-library/svelte";
import { describe, expect, it } from "vitest";
import StateGalleryView from "./StateGalleryView.svelte";
import { routeFromHash } from "../nav";

describe("StateGalleryView (QUI-G03)", () => {
  it("shows every shared state and switches the theme, then restores the owner's", async () => {
    delete document.documentElement.dataset.theme;
    const view = render(StateGalleryView);
    for (const name of ["Empty", "Loading", "Working", "Needs permission", "Error", "Done", "Pending action", "Long content", "Overlay"]) {
      expect(screen.getByRole("heading", { name })).toBeInTheDocument();
    }
    expect(screen.getByText("Reading 2 emails from Anna…")).toBeInTheDocument();
    expect(screen.getByTestId("gallery-decision")).toBeInTheDocument();
    await fireEvent.click(screen.getByLabelText("Dark"));
    expect(document.documentElement.dataset.theme).toBe("dark");
    view.unmount();
    expect(document.documentElement.dataset.theme).toBeUndefined();
  });

  it("opens the shared form dialog as its overlay specimen", async () => {
    render(StateGalleryView);
    await fireEvent.click(screen.getByRole("button", { name: "Open a form dialog" }));
    expect(screen.getByRole("dialog", { hidden: true, name: "Example form" })).toBeInTheDocument();
  });

  it("is a route in development builds", () => {
    expect(import.meta.env.DEV).toBe(true);
    expect(routeFromHash("#/state-gallery")).toBe("state-gallery");
  });
});
