import { describe, expect, it } from "vitest";
import { briefLanguage, briefSources, connectHref, firstBriefRun, morningBriefRequest, showBriefOffer } from "./morningBrief";

describe("morning brief routine", () => {
  it("runs later today when the time has not passed", () => {
    const run = firstBriefRun("07:30", "daily", new Date(2026, 11, 14, 6, 0));
    expect([run.getDate(), run.getHours(), run.getMinutes()]).toEqual([14, 7, 30]);
  });

  it("moves to tomorrow once the time has passed", () => {
    expect(firstBriefRun("07:30", "daily", new Date(2026, 11, 14, 9, 0)).getDate()).toBe(15);
  });

  it("skips the weekend for weekdays", () => {
    const friday = new Date(2026, 11, 18, 9, 0);
    expect(firstBriefRun("07:30", "weekdays", friday).getDay()).toBe(1);
    expect(firstBriefRun("07:30", "daily", friday).getDay()).toBe(6);
  });

  it("refuses a time that is not HH:MM", () => {
    expect(() => firstBriefRun("7am", "daily")).toThrow();
    expect(() => firstBriefRun("25:00", "daily")).toThrow();
  });

  it("asks for a repeating task that runs the skill in the owner's language and delivers nowhere", () => {
    const request = morningBriefRequest("07:30", "weekdays", "Europe/London", "English", new Date(2026, 11, 14, 6, 0));
    expect(request).toMatchObject({ title: "Morning brief", recurrence: "weekdays", timezone: "Europe/London", surface: "chat", missed_runs: "skip" });
    expect(request.description).toBe("Use the morning-brief skill to draw today's brief. Language: English.");
    expect(request).not.toHaveProperty("deliver_to");
  });

  it("names the language from the browser locale", () => {
    expect(briefLanguage("en-GB")).toBe("English");
    expect(briefLanguage("hi-IN")).toBe("Hindi");
  });
});

describe("morning brief offer on Home", () => {
  it("does not count connectors that require an existing event or message ID", () => {
    const sources = briefSources([
      { connector_id: "gmail", display_name: "Gmail", credential_configured: true },
      { connector_id: "gcal", display_name: "Google Calendar", credential_configured: true },
      { connector_id: "slack", display_name: "Slack", credential_configured: false },
    ]);
    expect(sources).toEqual({ calendar: null, email: null, chat: null });
  });

  it("lets Outlook serve calendar and email", () => {
    const sources = briefSources([{ connector_id: "outlook", display_name: "Outlook", credential_configured: true }]);
    expect(sources.calendar).toBe("Outlook");
    expect(sources.email).toBe("Outlook");
  });

  it("shows until answered, and never beside an existing brief", () => {
    expect(showBriefOffer(null, [])).toBe(true);
    expect(showBriefOffer("dismissed", [])).toBe(false);
    expect(showBriefOffer(null, ["Morning brief"])).toBe(false);
  });

  it("links a role to the connector it suggests", () => {
    expect(connectHref("gcal")).toBe("#/connections?add=gcal");
  });
});

describe("morning brief sources", () => {
  it("sends Chat to Slack's own server in the connector directory, not a removed built-in", async () => {
    const { BRIEF_ROLES } = await import("./morningBrief");
    const chat = BRIEF_ROLES.find((r) => r.id === "chat");
    expect(chat?.connectors[0]?.href).toBe("#/connections?tab=advanced&kind=mcp");
  });
});
