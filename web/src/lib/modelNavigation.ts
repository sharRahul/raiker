/**
 * The addresses Add model opens on, shared by the page and its live catalogue.
 * `account` is the provider list, filtered to accounts; the rest open a step.
 */
export const MODEL_ADD_SOURCES = [
  {
    id: "local",
    name: "On this computer",
    category: "This computer",
    description: "A model this machine runs itself. Nothing you send leaves it.",
  },
  {
    id: "account",
    name: "An account I have",
    category: "Accounts",
    description: "Anthropic, OpenAI, Gemini or another provider, with your own key.",
  },
  {
    id: "huggingface",
    name: "Hugging Face",
    category: "This computer",
    description: "Download an open model and run it on this computer.",
  },
  {
    id: "custom",
    name: "Your own server",
    category: "Servers",
    description: "A vLLM, home-lab or other OpenAI-compatible server you control.",
  },
];


export const MODEL_SETTINGS_PANELS = [
  { id: "serving", label: "Running models" },
  { id: "library", label: "Library" },
  { id: "activity", label: "Activity" },
  { id: "advanced", label: "Advanced" },
];
