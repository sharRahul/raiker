/**
 * The sign-in screen's per-provider facts, out of the Models page.
 *
 * Pure data and one lookup, so it is read by whichever component draws the
 * sign-in dialog and tested without rendering anything.
 */
import { providerName } from "../../format";

// Provider brand metadata for the sign-in screen. Each provider is researched
// and matches its real auth surface:
//   - the hosted provider: API key only (docs.anthropic.com — x-api-key, no OAuth)
//   - the chat-completions provider: API key (platform.openai.com — Bearer; account login is for the
//     dashboard, not the API itself)
//   - Gemini: API key (AI Studio) AND Google login (Vertex AI / ADC)
//   - OpenRouter: API key only (openrouter.ai — Bearer)
//   - Hugging Face: access token AND login (HF tokens "used in place of
//     password"; huggingface.co/docs)
//   - Ollama local: no auth; Ollama Cloud: API key
// Raiker stores the credential in its encrypted vault — it does not perform a
// real OAuth redirect (that needs backend client-id/redirect support). The
// "Sign in" button links to the provider's key/token page so the user can
// grab one, then paste it here.
export type AuthMethod = "login" | "apikey";
export interface Brand {
  tint: string;
  headline: string;
  credentialLabel: string;
  hint: string;
  authMethods: AuthMethod[];
  loginUrl?: string;
  loginLabel?: string;
}
/** Where each hosted API issues its keys, and the card's accent colour. */
const HOSTED_API_KEYS: Record<string, { page: string; tint: string }> = {
  deepseek: { page: "https://platform.deepseek.com/api_keys", tint: "#4d6bfe" },
  groq: { page: "https://console.groq.com/keys", tint: "#f55036" },
  mistral: { page: "https://console.mistral.ai/api-keys", tint: "#fa520f" },
  xai: { page: "https://console.x.ai", tint: "#111111" },
  together: { page: "https://api.together.ai/settings/api-keys", tint: "#0f6fff" },
  fireworks: { page: "https://fireworks.ai/account/api-keys", tint: "#6720ff" },
  "nvidia-nim": { page: "https://build.nvidia.com", tint: "#76b900" },
  cerebras: { page: "https://cloud.cerebras.ai", tint: "#f15a29" },
  zai: { page: "https://z.ai/manage-apikey/apikey-list", tint: "#111111" },
  moonshot: { page: "https://platform.kimi.ai/console/api-keys", tint: "#111111" },
  qwen: { page: "https://modelstudio.console.alibabacloud.com/ap-southeast-1/settings/api-key", tint: "#615ced" },
  minimax: { page: "https://platform.minimax.io/user-center/basic-information/interface-key", tint: "#e2167e" },
  perplexity: { page: "https://console.perplexity.ai/project/keys", tint: "#22b8cd" },
};

/** What an owner should know before pasting this provider's key. */
const PROVIDER_NOTES: Record<string, string> = {
  zai: "Z.ai documents no way to list its models, so Raiker offers the ones its documentation names. The key is checked when a model is tested. A GLM Coding Plan key uses a different address and will not work here.",
  moonshot: "Kimi models from Moonshot AI's international platform. A key from its China platform will not work here.",
  qwen: "Alibaba Cloud Model Studio, Singapore region; a key from another region will not work here. Raiker offers the Qwen models its documentation recommends, and the key is checked when a model is tested.",
  perplexity: "Uses Perplexity's Orchestrator API: your prompt goes to Perplexity, which passes it to the model you choose, including models made by other companies. Perplexity's own web-searching Sonar models are not offered.",
};

export function providerNote(provider: string): string | null {
  return PROVIDER_NOTES[provider] ?? null;
}

export function brand(provider: string): Brand {
  switch (provider) {
    case "anthropic":
      return {
        tint: "#d97757",
        headline: "Connect to Anthropic",
        credentialLabel: "Anthropic API key",
        hint: "",
        authMethods: ["apikey"],
        loginUrl: "https://console.anthropic.com/settings/keys",
        loginLabel: "Get an Anthropic key",
      };
    case "openai":
      // Sign-in here means signing in to the chat-completions provider *platform* account —
      // Google, Microsoft, and Apple all work — to create an API key, which
      // is then pasted below. It deliberately does not claim to use a subscription service
      // subscription: the subscription service Plus/Pro and the API are separately billed, and
      // no subscription grants a third-party app API access. Saying so here
      // is cheaper than a user discovering it through a 401.
      return {
        tint: "#10a37f",
        headline: "Connect to OpenAI",
        credentialLabel: "OpenAI API key",
        hint: "API usage is billed separately from ChatGPT. A Plus or Pro plan does not include it; to use a plan, choose ChatGPT subscription instead.",
        authMethods: ["login", "apikey"],
        loginUrl: "https://platform.openai.com/api-keys",
        loginLabel: "Get an OpenAI key",
      };
    case "gemini":
      return {
        tint: "#4285f4",
        headline: "Connect to Google AI",
        credentialLabel: "Gemini API key",
        hint: "",
        authMethods: ["login", "apikey"],
        loginUrl: "https://aistudio.google.com/apikey",
        loginLabel: "Get a Gemini key",
      };
    case "openrouter":
      return {
        tint: "#6b3fa0",
        headline: "Connect to OpenRouter",
        credentialLabel: "OpenRouter API key",
        hint: "",
        authMethods: ["apikey"],
        loginUrl: "https://openrouter.ai/keys",
        loginLabel: "Get an OpenRouter key",
      };
    case "huggingface":
      return {
        tint: "#ff9d00",
        headline: "Connect to Hugging Face",
        credentialLabel: "Hugging Face access token",
        hint: "",
        authMethods: ["login", "apikey"],
        loginUrl: "https://huggingface.co/settings/tokens",
        loginLabel: "Get a Hugging Face token",
      };
    case "ollama-cloud":
      return {
        tint: "#22c55e",
        headline: "Connect to Ollama Cloud",
        credentialLabel: "Ollama Cloud API key",
        hint: "Create a key from your Ollama Cloud account.",
        authMethods: ["apikey"],
      };
    case "deepseek":
    case "groq":
    case "mistral":
    case "xai":
    case "together":
    case "fireworks":
    case "nvidia-nim":
    case "cerebras":
    case "zai":
    case "moonshot":
    case "qwen":
    case "minimax":
    case "perplexity": {
      // Provider breadth: each is a chat-completions hosted API that
      // authenticates with a bearer API key and nothing else.
      const hosted = HOSTED_API_KEYS[provider];
      const note = providerNote(provider);
      return {
        tint: hosted.tint,
        headline: `Connect to ${providerName(provider)}`,
        credentialLabel: `${providerName(provider)} API key`,
        hint: note ?? "",
        authMethods: ["apikey"],
        loginUrl: hosted.page,
        loginLabel: `Get a ${providerName(provider)} key`,
      };
    }
    case "openai-compatible":
      return {
        tint: "#0f766e",
        headline: "Connect your endpoint",
        credentialLabel: "API key (optional)",
        hint: "A custom OpenAI-compatible endpoint you control (vLLM, home-lab, etc.).",
        authMethods: ["apikey"],
      };
    default:
      return {
        tint: "#0f766e",
        headline: `Connect to ${providerName(provider)}`,
        credentialLabel: "API key",
        hint: "",
        authMethods: ["apikey"],
      };
  }
}
