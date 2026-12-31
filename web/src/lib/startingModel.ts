/**
 * The first model to use from a provider that has just been connected.
 *
 * Connecting an account and then being asked to pick from four hundred names
 * is two jobs, and only the first one needs the owner. Raiker reads the
 * provider's own catalogue, tests its newest mid-size model, and works down
 * until one answers. First-run setup and Add model share this, so both make
 * the same choice. The owner can change it afterwards in either place.
 */
import { api } from "./api";
import type { ProviderModelList } from "./apiTypes";
import { listCatalogue } from "./providerConnections";
import { autoChooseOrder } from "./recommendedModels";

export interface StartingModelTry {
  model: string;
  index: number;
  total: number;
}

export type StartingModelOutcome =
  | { status: "found"; model: string }
  /** The provider listed models and none of the ones tried answered. */
  | { status: "none"; tried: number }
  /** The provider would not list its models; `list` or `reasonCode` says why. */
  | { status: "unlisted"; list: ProviderModelList | null; reasonCode: string | null }
  | { status: "stopped" };

export async function findStartingModel(
  profileId: string,
  options: { ontry?: (attempt: StartingModelTry) => void; stopped?: () => boolean } = {},
): Promise<StartingModelOutcome> {
  const outcome = await listCatalogue(profileId);
  if (!outcome.ok) return { status: "unlisted", list: null, reasonCode: outcome.reasonCode };
  if (outcome.list.status !== "available") {
    return { status: "unlisted", list: outcome.list, reasonCode: outcome.list.reason_code };
  }
  const candidates = autoChooseOrder(outcome.list.models);
  for (const [index, model] of candidates.entries()) {
    if (options.stopped?.()) return { status: "stopped" };
    options.ontry?.({ model, index: index + 1, total: candidates.length });
    try {
      const check = await api.checkModelReadiness(profileId, model);
      if (check?.ready) return options.stopped?.() ? { status: "stopped" } : { status: "found", model };
    } catch {
      // One refused model says nothing about the next one down.
    }
  }
  return { status: "none", tried: candidates.length };
}
