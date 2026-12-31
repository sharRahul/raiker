import { fireEvent, render, screen } from "@testing-library/svelte";
import { beforeEach, describe, expect, it } from "vitest";
import { previewAddress } from "../pagePreview";
import PagePreview from "./PagePreview.svelte";

const raiker = { hostname: "127.0.0.1", port: "8765" };

describe("page preview address", () => {
  it("frames the page under the other loopback name, so it never gets Raiker's cookies", () => {
    expect(previewAddress("127.0.0.1:5173/app", raiker)).toEqual({
      ok: true, shown: "http://localhost:5173/app", frame: "http://localhost:5173/app",
    });
    expect(previewAddress("5173", { hostname: "localhost", port: "8765" })).toMatchObject({
      ok: true, frame: "http://127.0.0.1:5173/",
    });
  });

  it.each([
    "https://example.com", "example.com", "http://192.168.1.4:3000", "file:///etc/hosts",
    "javascript:alert(1)", "http://user:pw@localhost:3000", "localhost:8765", "127.0.0.1:8765", "[::1]:8765", "",
    "http://localhost.evil.test:3000",
  ])("refuses %s", (address) => {
    expect(previewAddress(address, raiker).ok).toBe(false);
  });

  it("is not offered to another device", () => {
    expect(previewAddress("localhost:5173", { hostname: "raiker.example", port: "" }).ok).toBe(false);
  });
});

describe("PagePreview", () => {
  beforeEach(() => window.localStorage.clear());

  it("loads nothing until Open, then a sandboxed frame", async () => {
    window.localStorage.setItem("raiker.build.previewAddress.r1", "http://localhost:5173/");
    render(PagePreview, { repoId: "r1" });
    expect(screen.queryByTitle(/preview of/i)).toBeNull();
    await fireEvent.click(screen.getByRole("button", { name: "Open" }));
    const frame = screen.getByTitle("Preview of http://localhost:5173/");
    const sandbox = frame.getAttribute("sandbox") ?? "";
    expect(sandbox).not.toContain("allow-top-navigation");
    expect(sandbox).not.toContain("allow-popups");
  });

  it("explains a refused address", async () => {
    render(PagePreview, { repoId: "r2" });
    await fireEvent.input(screen.getByLabelText("Address of your page"), { target: { value: "https://example.com" } });
    await fireEvent.click(screen.getByRole("button", { name: "Open" }));
    expect(screen.getByRole("alert")).toHaveTextContent("running on this computer");
  });
});
