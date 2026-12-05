// 06 §3 — routing rules are saved per sender and previewed by the host.
import { fireEvent, render, screen } from "@testing-library/svelte";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../api";
import ChannelSenderRoutes from "./ChannelSenderRoutes.svelte";

afterEach(() => vi.restoreAllMocks());

const projects = { active_project_id: null, projects: [{ project_id: "proj_ops", name: "Ops", root_subpath: "ops", created_at: "", session_count: 0, selected: false }] };

describe("ChannelSenderRoutes", () => {
  it("saves one rule per chosen sender with the read revision", async () => {
    vi.spyOn(api, "projects").mockResolvedValue(projects as never);
    const save = vi.spyOn(api, "setChannelSenderRoutes").mockResolvedValue({ ok: true, pairing_id: "chn_1", routes: [], revision: "r2" });
    const onsaved = vi.fn();
    render(ChannelSenderRoutes, { props: { pairingId: "chn_1", senders: ["4242", "5151"], revision: "r1", onsaved } });
    await screen.findAllByRole("option", { name: "Ops" });
    await fireEvent.change(screen.getByLabelText("Project for 4242"), { target: { value: "proj_ops" } });
    await fireEvent.click(screen.getByRole("button", { name: "Save rules" }));
    expect(save).toHaveBeenCalledWith("chn_1", [{ sender_id: "4242", project_id: "proj_ops", session_id: null }], "r1");
    expect(await screen.findByText("1 rule saved.")).toBeInTheDocument();
    expect(onsaved).toHaveBeenCalled();
  });

  it("previews a revoked sender's rule as not used", async () => {
    vi.spyOn(api, "projects").mockResolvedValue(projects as never);
    vi.spyOn(api, "previewChannelRoute").mockResolvedValue({
      rule: "pairing", sender_id: "5151", project_id: null, session_id: null, revision: "r1", reason_code: "channel_route_sender_revoked",
    });
    render(ChannelSenderRoutes, { props: { pairingId: "chn_1", senders: ["5151"] } });
    await fireEvent.click(screen.getByRole("button", { name: "Preview" }));
    expect(await screen.findByText(/no longer allowed, so its rule is not used/)).toBeInTheDocument();
  });
});
