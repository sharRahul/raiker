import { fireEvent, render, screen } from "@testing-library/svelte";
import { expect, it, vi } from "vitest";
import ChannelToken from "./ChannelToken.svelte";

const need = {
  name: "RAIKER_TELEGRAM_BOT_TOKEN", description: "", url: null, secret: true, required: true,
  present: false, source: null, storable: true,
};
const props = { label: "Telegram", busy: false, onremove: vi.fn(async () => true) };

it("saves a pasted token and clears it from the page", async () => {
  const onsave = vi.fn(async () => true);
  render(ChannelToken, { ...props, need, onsave });
  const field = screen.getByLabelText("Telegram bot token") as HTMLInputElement;
  expect(field.type).toBe("password");
  await fireEvent.input(field, { target: { value: " 123:abc " } });
  await fireEvent.click(screen.getByRole("button", { name: "Save token" }));
  expect(onsave).toHaveBeenCalledWith("123:abc");
  await vi.waitFor(() => expect(field.value).toBe(""));
});

it("offers no field for a token the host's environment sets", () => {
  render(ChannelToken, { ...props, need: { ...need, present: true, source: "environment" as const }, onsave: vi.fn() });
  expect(screen.queryByLabelText("Telegram bot token")).not.toBeInTheDocument();
});
