/**
 * The morning brief Home offers once first run is done.
 *
 * Home asks, once, whether the owner wants a brief each morning. The brief is
 * only as good as what it can read, so the offer leads with the sources — a
 * calendar, an inbox, a chat — and where to connect them (a connector, a
 * plugin or an MCP server), then the time. Yes makes one repeating task that
 * runs the shipped `morning-brief` skill. Nothing is delivered to a channel
 * from here: that needs the owner's separate yes in Tasks.
 */
import type { ConnectorView, TaskCreateRequest } from "./generated/apiContract";

export const MORNING_BRIEF_TITLE = "Morning brief";
export const MORNING_BRIEF_DEFAULT_TIME = "07:30";
/** Where Home remembers the owner answered the offer, on this device. */
export const MORNING_BRIEF_OFFER_KEY = "raiker.morningBriefOffer";

export type MorningBriefCadence = "weekdays" | "daily";

export type BriefRole = {
  id: "calendar" | "email" | "chat";
  label: string;
  /** Catalogue connectors that serve this role, first is the suggestion. */
  connectors: readonly { id: string; name: string; href?: string }[];
};

export const BRIEF_ROLES: readonly BriefRole[] = [
  { id: "calendar", label: "Calendar", connectors: [{ id: "outlook", name: "Outlook" }] },
  { id: "email", label: "Email", connectors: [{ id: "outlook", name: "Outlook" }] },
  // Slack is not built in: its own MCP server is in the connector directory.
  { id: "chat", label: "Chat", connectors: [{ id: "slack", name: "Slack", href: "#/connections?tab=advanced&kind=mcp" }] },
];

export const MCP_HREF = "#/connections?tab=advanced&kind=mcp";
export const PLUGINS_HREF = "#/connections?tab=advanced&kind=plugins";

export function connectHref(connectorId: string): string {
  return `#/connections?add=${encodeURIComponent(connectorId)}`;
}

/** For each role, the name of the connected service serving it, or null. */
export function briefSources(connectors: readonly Pick<ConnectorView, "connector_id" | "display_name" | "credential_configured">[]): Record<BriefRole["id"], string | null> {
  const connected = new Map(connectors.filter((c) => c.credential_configured).map((c) => [c.connector_id, c.display_name]));
  const out = {} as Record<BriefRole["id"], string | null>;
  for (const role of BRIEF_ROLES) {
    const hit = role.connectors.find((c) => connected.has(c.id));
    out[role.id] = hit === undefined ? null : (connected.get(hit.id) ?? hit.name);
  }
  return out;
}

/** Home shows the offer until the owner answers it, and never beside a brief that already exists. */
export function showBriefOffer(answered: string | null, taskTitles: readonly string[]): boolean {
  if (answered !== null && answered !== "") return false;
  return !taskTitles.some((title) => title.trim().toLowerCase() === MORNING_BRIEF_TITLE.toLowerCase());
}

/** The next local instant at `time` ("HH:MM") strictly after `now`, skipping weekends for `weekdays`. */
export function firstBriefRun(time: string, cadence: MorningBriefCadence, now: Date = new Date()): Date {
  const match = /^(\d{1,2}):(\d{2})$/.exec(time.trim());
  if (!match) throw new Error("A time is HH:MM.");
  const hours = Number(match[1]);
  const minutes = Number(match[2]);
  if (hours > 23 || minutes > 59) throw new Error("A time is HH:MM.");
  const run = new Date(now);
  run.setHours(hours, minutes, 0, 0);
  if (run <= now) run.setDate(run.getDate() + 1);
  if (cadence === "weekdays") {
    while (run.getDay() === 0 || run.getDay() === 6) run.setDate(run.getDate() + 1);
  }
  return run;
}

/** The brief's language, written into the routine so unattended runs never guess it. */
export function briefLanguage(locale: string): string {
  try {
    return new Intl.DisplayNames(["en"], { type: "language" }).of(locale.split("-")[0] ?? "en") ?? "English";
  } catch {
    return "English";
  }
}

export function morningBriefRequest(
  time: string,
  cadence: MorningBriefCadence,
  timezone: string,
  language: string,
  now: Date = new Date(),
): TaskCreateRequest {
  return {
    title: MORNING_BRIEF_TITLE,
    description: `Use the morning-brief skill to draw today's brief. Language: ${language}.`,
    surface: "chat",
    scheduled_at: firstBriefRun(time, cadence, now).toISOString(),
    recurrence: cadence,
    timezone,
    missed_runs: "skip",
  };
}
