/**
 * Which bundled mark stands for a third party.
 *
 * Every mark is a file Raiker serves. None is fetched from the service, because
 * asking a site for its icon tells that site what the owner uses.
 */

import type { IconName } from "./icons";

const P = "/provider-logos";
const C = "/connector-logos";

export interface Mark {
  name: string;
  src: string;
}

/** The mark of the service or program that answers. */
export const PROVIDER_MARKS: Record<string, string> = {
  anthropic: `${P}/letters-mark.svg`,
  cerebras: `${P}/cerebras.svg`,
  "chatgpt-codex": `${P}/blossom-mark.svg`,
  deepseek: `${P}/whale-mark.svg`,
  fireworks: `${P}/fireworks.svg`,
  gemini: `${P}/google.ico`,
  groq: `${P}/groq.svg`,
  huggingface: `${P}/huggingface.svg`,
  "llama.cpp": `${P}/llamacpp.svg`,
  "lm-studio": `${P}/lmstudio.svg`,
  minimax: `${P}/minimax.svg`,
  mistral: `${P}/mistral.svg`,
  moonshot: `${P}/moonshot.svg`,
  "nvidia-nim": `${P}/nvidia.svg`,
  ollama: `${P}/ollama.svg`,
  "ollama-cloud": `${P}/ollama.svg`,
  openai: `${P}/blossom-mark.svg`,
  openrouter: `${P}/openrouter.svg`,
  perplexity: `${P}/pages-mark.svg`,
  qwen: `${P}/qwen.svg`,
  together: `${P}/together.svg`,
  xai: `${P}/xai.svg`,
  zai: `${P}/zai.svg`,
};

/**
 * Who made a model, from its published name. First match wins, so a model
 * distilled from another (`deepseek-r1-distill-llama`) goes to its publisher.
 */
const MAKERS: [RegExp, Mark][] = [
  [/deepseek/, { name: "DeepSeek", src: `${P}/whale-mark.svg` }],
  [/nemotron|nvidia/, { name: "NVIDIA", src: `${P}/nvidia.svg` }],
  [/claude/, { name: "Anthropic", src: `${P}/letters-mark.svg` }],
  [/gemma|gemini/, { name: "Google", src: `${P}/google.ico` }],
  [/gpt-|(^|\/)o[134](-|$)/, { name: "OpenAI", src: `${P}/blossom-mark.svg` }],
  [/qwen|qwq/, { name: "Qwen", src: `${P}/qwen.svg` }],
  [/mistral|mixtral|ministral|magistral|codestral|devstral/, { name: "Mistral AI", src: `${P}/mistral.svg` }],
  [/kimi|moonshot/, { name: "Moonshot AI", src: `${P}/moonshot.svg` }],
  [/minimax/, { name: "MiniMax", src: `${P}/minimax.svg` }],
  [/(^|[/-])glm|zai-org/, { name: "Z.ai", src: `${P}/zai.svg` }],
  [/grok/, { name: "xAI", src: `${P}/xai.svg` }],
  [/(^|\/)phi-?\d/, { name: "Microsoft", src: `${P}/microsoft.svg` }],
  [/(^|[/-])(meta-)?(code)?llama/, { name: "Meta", src: `${P}/meta.svg` }],
];

/** The maker's mark, or null when the name does not say who made it. */
export function modelMaker(model: string | null | undefined): Mark | null {
  const name = (model ?? "").toLowerCase();
  return MAKERS.find(([pattern]) => pattern.test(name))?.[1] ?? null;
}

const SERVICES = new Set([
  "ahrefs", "asana", "atlassian", "clickup", "datadog", "discord", "expensify", "figma", "github", "gmail",
  "google-calendar", "hex", "huggingface", "intercom", "linear", "microsoft", "notion", "pagerduty", "paypal", "shopify", "signal", "similarweb",
  "slack", "square", "stripe", "telegram", "trello", "wix", "xero", "zapier", "zoom",
]);

/** Marks their company publishes only as a picture, not as a drawing. */
const PICTURES = new Set([
  "airwallex", "amplitude", "apollo", "clay", "docusign", "klaviyo", "monday", "ramp", "supermetrics",
]);

/** Other ids and hosts that are the same service, or a product of its maker. */
const ALIASES: Record<string, string> = {
  "github-account": "github",
  githubcopilot: "github",
  datadoghq: "datadog",
  squareup: "square",
  outlook: "microsoft",
  teams: "microsoft",
  jira: "atlassian",
  confluence: "atlassian",
  gmailmcp: "gmail",
  calendarmcp: "google-calendar",
};

/** Raiker's own ways in, and services with no company behind them, are drawn. */
const GLYPHS: Record<string, IconName> = {
  cli: "terminal", tui: "terminal", rest: "code", ide: "code", webhooks: "connections", mcp: "tool",
  web_ui: "globe", browser_extension: "globe", dashboard: "home", desktop: "system", hotkeys: "fast-forward",
  email: "send", voice: "mic", mobile: "system", apple_mobile: "system", android_mobile: "system",
};

/** The drawn icon for a channel that has no brand mark. */
export function channelGlyph(id: string): IconName | undefined {
  return id.startsWith("channel.") ? GLYPHS[id.slice("channel.".length)] : undefined;
}

/** The mark for a connector, a channel (`channel.slack`) or a service id. */
export function serviceMark(id: string): string | undefined {
  const plain = id.toLowerCase().replace(/^channel\./, "");
  const known = ALIASES[plain] ?? plain;
  if (PICTURES.has(known)) return `${C}/${known}.png`;
  return SERVICES.has(known) ? `${C}/${known}.svg` : undefined;
}

/**
 * The service behind an MCP server. Its address decides; a name the owner typed
 * is used only when there is no address, so a server at another address cannot
 * wear a known company's mark by being called after it.
 */
export function mcpServiceId(name: string, address: string | null | undefined): string {
  const host = address && URL.canParse(address) ? new URL(address).hostname.toLowerCase() : "";
  if (!host) return address ? address : name;
  const labels = host.split(".");
  if (host.endsWith(".googleapis.com")) return labels[0];
  return labels.at(-2) ?? host;
}
