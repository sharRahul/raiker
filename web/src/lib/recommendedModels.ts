/**
 * A short, ordered list of chat models to recommend from a provider's catalogue.
 *
 * A provider's `/models` answer is a dump, not a menu. OpenAI's lists about a
 * hundred entries: transcription, realtime voice, audio, text-to-speech,
 * moderation, images, and a dated snapshot beside nearly every model. Hermes
 * Agent's picker shows "the agentic models Hermes recommends for that provider,
 * not the raw /models dump", and that is what this does. It uses rules rather
 * than a hand-kept list of names, because names change every few weeks and a
 * stale list is worse than none.
 *
 * The rules:
 * 1. Drop what cannot hold a conversation, plus routing variants of a model
 *    that already appears (`:batch`, `:tee`).
 * 2. Drop a dated snapshot (`gpt-5.4-2026-03-05`, `…-1214`) when its undated
 *    name is also listed: they are the same model.
 * 3. Drop specialised editions (`-healthcare`, `-search-api`) from the short
 *    list. They are still in "Show all".
 * 4. Newest version first.
 *
 * The full catalogue stays one click away; nothing here hides a model for good.
 */

const NOT_FOR_CHAT = [
  /(^|[/\-_])(transcribe|transcription|diarize)([-_.:]|$)/i,
  /(^|[/\-_])realtime([-_.:]|$)/i,
  /(^|[/\-_])audio([-_.:]|$)/i,
  /(^|[/\-_])live([-_.:]|$)/i,
  /(^|[/\-_])tts([-_.:]|$)/i,
  /(^|[/\-_])whisper/i,
  /(^|[/\-_])translate([-_.:]|$)/i,
  /(^|[/\-_])(text-)?embed(ding)?s?([-_.:]|$)/i,
  /(^|[/\-_])moderation/i,
  /(^|[/\-_])rerank/i,
  /(^|[/\-_])(dall-e|imagen|sora|lyria)/i,
  /[-_]image([-_.:]|$)/i,
  /(^|[/\-_])(nano-banana)/i,
];

/** Routing variants of a model already listed under its plain name. */
const VARIANT_SUFFIX = /:(batch|tee|beta|extended|nitro|floor|online)$/i;

/** Specialised editions: kept in Show all, left out of the short list. */
const SPECIALISED = /(^|[-_])(healthcare|search-api|search-preview|codex|computer-use|deep-research|contributor)([-_.:]|$)/i;

/** A trailing date stamp: -2026-03-05, -20260305, -0305, -1214. */
const DATE_STAMP = /[-_](\d{4}-\d{2}-\d{2}|\d{8}|\d{4})$/;

/** What a model is for, in a few words, from its own name. */
export function modelHint(model: string): string {
  const name = model.toLowerCase();
  if (/(^|[-_/])(nano|lite|flash-lite|tiny)([-_.:]|$)/.test(name)) return "Fastest and cheapest";
  if (/(^|[-_/])(mini|flash|haiku|small|air|turbo)([-_.:]|$)/.test(name)) return "Fast and cheap";
  if (/(^|[-_/])(pro|max|opus|ultra|large)([-_.:]|$)/.test(name)) return "Most capable, slower and dearer";
  return "";
}

/** Whether a model can answer a chat turn at all. */
export function isChatModel(model: string): boolean {
  return !NOT_FOR_CHAT.some((pattern) => pattern.test(model));
}

/** Version numbers in a model name, for ordering: `gpt-6.2-astra` → [6, 2]. */
function versionOf(model: string): number[] {
  const bare = model.replace(VARIANT_SUFFIX, "").replace(DATE_STAMP, "");
  const match = bare.match(/(\d+(?:\.\d+)*)/);
  return match ? match[1].split(".").map(Number) : [];
}

function compareVersions(a: number[], b: number[]): number {
  for (let i = 0; i < Math.max(a.length, b.length); i++) {
    const diff = (b[i] ?? -1) - (a[i] ?? -1);
    if (diff !== 0) return diff;
  }
  return 0;
}

/** The chat models of a catalogue, newest first, without duplicates or snapshots. */
export function chatModelsNewestFirst(catalogue: string[]): string[] {
  const plain = new Set(catalogue.filter((model) => !VARIANT_SUFFIX.test(model) && !DATE_STAMP.test(model)));
  const kept = catalogue.filter((model) => {
    if (!isChatModel(model)) return false;
    if (VARIANT_SUFFIX.test(model)) return !plain.has(model.replace(VARIANT_SUFFIX, ""));
    if (DATE_STAMP.test(model)) return !plain.has(model.replace(DATE_STAMP, ""));
    return true;
  });
  const order = new Map(catalogue.map((model, index) => [model, index]));
  return kept.sort(
    (a, b) => compareVersions(versionOf(a), versionOf(b)) || (order.get(a) ?? 0) - (order.get(b) ?? 0),
  );
}

/** How many models the short list shows. */
export const RECOMMENDED_COUNT = 5;

/**
 * The short list: the newest general chat models, plus at least one fast one
 * when the catalogue has any, so the list offers a cheaper choice too.
 */
export function recommendedModels(catalogue: string[], count = RECOMMENDED_COUNT): string[] {
  const ranked = chatModelsNewestFirst(catalogue).filter((model) => !SPECIALISED.test(model));
  const top = ranked.slice(0, count);
  const fast = ranked.find((model) => modelHint(model).startsWith("Fast"));
  if (fast && !top.includes(fast) && top.length > 0) top[top.length - 1] = fast;
  return top;
}

/**
 * Setup's automatic choice: the order it tests models in. A mid-size model
 * first (not the cheapest, not the dearest), newest version first; when the
 * newest are refused it falls back version by version (6.x, then 5.5, 5.4…)
 * before trying fast, most capable or fastest editions.
 */
export function autoChooseOrder(catalogue: string[], limit = 12): string[] {
  const ranked = chatModelsNewestFirst(catalogue).filter((model) => !SPECIALISED.test(model));
  const tier = (model: string): number => {
    const hint = modelHint(model);
    if (hint === "") return 0;
    if (hint === "Fast and cheap") return 1;
    if (hint.startsWith("Most capable")) return 2;
    return 3;
  };
  // One model per version and tier: when one 6.2 edition is refused the
  // others usually are too, so the next try is the next version down.
  const seen = new Set<string>();
  return ranked
    .map((model, index) => ({ model, index }))
    .sort((a, b) => tier(a.model) - tier(b.model) || a.index - b.index)
    .filter((item) => {
      const key = `${tier(item.model)}:${versionOf(item.model).join(".")}`;
      if (seen.has(key)) return false;
      seen.add(key);
      return true;
    })
    .slice(0, limit)
    .map((item) => item.model);
}
