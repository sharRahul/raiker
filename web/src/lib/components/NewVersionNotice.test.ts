import { fireEvent, render, screen, waitFor } from "@testing-library/svelte";
import { afterEach, expect, it, vi } from "vitest";
import { api } from "../api";
import type { UpdateNotice } from "../apiTypes";
import NewVersionNotice from "./NewVersionNotice.svelte";

afterEach(() => vi.restoreAllMocks());

const URL = "https://github.com/sharRahul/Raiker/releases/download/v2.0.0/Raiker-2.0.0-macos-arm64.dmg";
const notice = (partial: Partial<UpdateNotice> = {}): UpdateNotice => ({
  enabled: true, version: "2.0.0", show: true,
  download: { version: "2.0.0", url: URL, size: 1, notes: null, released_at: null }, ...partial,
});

it("says a new version is out and downloads it only when asked", async () => {
  vi.spyOn(api, "updateNotice").mockResolvedValue(notice());
  render(NewVersionNotice);
  expect(await screen.findByText("Raiker 2.0.0 is out")).toBeInTheDocument();
  const update = screen.getByRole("link", { name: "Update" });
  expect(update).toHaveAttribute("href", URL);
  await fireEvent.click(update);
  expect(screen.getByText(/quit Raiker and open the file/)).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: "Update" })).not.toBeInTheDocument();
});

it("Later hides it and tells the host which version", async () => {
  vi.spyOn(api, "updateNotice").mockResolvedValue(notice());
  const set = vi.spyOn(api, "setUpdateNotice").mockResolvedValue(notice({ show: false }));
  render(NewVersionNotice);
  await fireEvent.click(await screen.findByRole("button", { name: "Later" }));
  expect(set).toHaveBeenCalledWith({ later_version: "2.0.0" });
  expect(screen.queryByText("Raiker 2.0.0 is out")).not.toBeInTheDocument();
});

it("installs on a copy that updates itself, asking again when work would stop", async () => {
  vi.spyOn(api, "updateNotice").mockResolvedValue(notice({ download: null }));
  const apply = vi.spyOn(api, "applyHostUpdate").mockResolvedValue(
    { ok: false, updating: false, reason_code: "waiting_work", message: "" } as never,
  );
  render(NewVersionNotice);
  await fireEvent.click(await screen.findByRole("button", { name: "Update" }));
  await fireEvent.click(await screen.findByRole("button", { name: "Update anyway" }));
  await waitFor(() => expect(apply.mock.calls).toEqual([[false], [true]]));
});

it("stays away when there is nothing to say or the host does not answer", async () => {
  const read = vi.spyOn(api, "updateNotice").mockResolvedValueOnce(notice({ show: false })).mockRejectedValue(new Error("x"));
  render(NewVersionNotice, { props: { intervalMs: 5 } });
  await waitFor(() => expect(read.mock.calls.length).toBeGreaterThan(2));
  expect(screen.queryByText(/is out/)).not.toBeInTheDocument();
});
