import { afterEach, describe, expect, it, vi } from "vitest";

import { announceResponseReady, testDesktopNotice } from "./desktopNotice";
import { applyUiPrefs, uiPrefs } from "./prefs.svelte";

class FakeNotification {
  static permission = "granted";
  static shown: { title: string; body: string }[] = [];
  static latest: FakeNotification | undefined;
  onclick: (() => void) | null = null;
  onshow: (() => void) | null = null;
  onerror: (() => void) | null = null;
  readonly icon?: string;
  constructor(title: string, options: { body: string; icon?: string }) {
    this.icon = options.icon;
    FakeNotification.latest = this;
    FakeNotification.shown.push({ title, body: options.body });
  }
  close() {}
}

function hidden(value: boolean) {
  Object.defineProperty(document, "hidden", { configurable: true, get: () => value });
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
  FakeNotification.shown = [];
  FakeNotification.latest = undefined;
  hidden(false);
});

describe("desktop delivery checks", () => {
  it("distinguishes display confirmation, rejection and no acknowledgement", async () => {
    vi.useFakeTimers();
    vi.stubGlobal("Notification", FakeNotification);
    applyUiPrefs({ "notification.desktop": true });
    const sample = { title: "Test", body: "", tag: "test" };

    const confirmed = testDesktopNotice(sample);
    expect(FakeNotification.latest?.icon).toBe("/raiker-mark.png?v=raven3");
    FakeNotification.latest?.onshow?.();
    await expect(confirmed).resolves.toBe("shown");

    const rejected = testDesktopNotice(sample);
    FakeNotification.latest?.onerror?.();
    await expect(rejected).resolves.toBe("failed");

    const unconfirmed = testDesktopNotice(sample);
    await vi.advanceTimersByTimeAsync(4_000);
    await expect(unconfirmed).resolves.toBe("unconfirmed");
  });
});

describe("QUI-F05 Response ready", () => {
  it("is said on the desktop only while Raiker is in the background", () => {
    vi.stubGlobal("Notification", FakeNotification);
    applyUiPrefs({ "notification.desktop": true });
    hidden(false);
    expect(announceResponseReady("Plan my week", "#/new-chat?session=s1", "r1", false)).toBe(false);
    hidden(true);
    expect(announceResponseReady("Plan my week", "#/new-chat?session=s1", "r1", false)).toBe(true);
    expect(FakeNotification.shown).toEqual([{ title: "Response ready", body: "Raiker answered in “Plan my week”." }]);
  });

  it("follows its own switch and quiet hours", () => {
    vi.stubGlobal("Notification", FakeNotification);
    hidden(true);
    applyUiPrefs({ "notification.desktop": true, "notification.interrupt.responses": false });
    expect(uiPrefs.responses).toBe(false);
    expect(announceResponseReady("x", "#/new-chat", "r2", false)).toBe(false);
    applyUiPrefs({ "notification.desktop": true });
    expect(announceResponseReady("x", "#/new-chat", "r3", true)).toBe(false);
    expect(FakeNotification.shown).toEqual([]);
  });
});
