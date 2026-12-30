/**
 * RU-08 — what works on this computer, each with the page that fixes it. BUG-364: the rules live on the host (`raiker/app/readiness_facts.py`,
 * `GET /api/health/facts`) so Health, first run and `raiker doctor` print one
 * list. This module only names the shape the views use.
 */
import type { ReadinessFact } from "./generated/apiContract";

export type HealthFact = ReadinessFact;
export type HealthFactState = ReadinessFact["state"];
