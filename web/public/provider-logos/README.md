# Provider logo sources

These assets are bundled unchanged and used only to identify the selected
provider next to its model. They do not imply endorsement or sponsorship.
Some files are named for the shape they draw; `src/lib/brandMarks.ts` says which
provider each one stands for.

| Provider | Asset source | Usage basis |
| --- | --- | --- |
| Anthropic | [Anthropic press kit](https://www.anthropic.com/press-kit) | Published media asset |
| Ollama / Ollama Cloud | [Ollama logo in the official repository](https://github.com/ollama/ollama/blob/main/docs/ollama-logo.svg) | Repository asset (MIT-licensed project) |
| OpenRouter | [OpenRouter official integration demo](https://openrouterteam.github.io/sign-in-with-openrouter/) | Published integration SVG |
| Hugging Face | [Hugging Face brand assets](https://huggingface.co/brand) | Official downloadable asset |
| OpenAI | [OpenAI Blossom](https://commons.wikimedia.org/wiki/File:OpenAI_logo_2025_%28symbol%29.svg), attributed to OpenAI | Exact square symbol; subject to [OpenAI's marks terms](https://openai.com/brand/) |
| hosted assistant subscription | Same OpenAI symbol as above | The subscription is an OpenAI account reached through the local subscription client |
| Google | [Google hosted brand icon](https://www.gstatic.com/images/branding/product/ico/googleg_lodp.ico) | Official brand asset; subject to Google's brand-feature guidance |
| Cerebras, DeepSeek, Fireworks, Groq, LM Studio, Meta, Microsoft, MiniMax, Mistral AI, Moonshot AI, NVIDIA, Perplexity, Qwen, Together, xAI, Z.ai | Copied from an MIT-licensed project that bundles them; the first publisher of each file is not recorded | Identifies the provider or model maker; the marks remain their owners' trademarks |
| llama.cpp | [Icon in the official repository](https://github.com/ggml-org/llama.cpp/blob/2cfef4d117d67ab1dec002915b48a15d11ee1973/media/llama1-icon-transparent.svg) | MIT License, Copyright (c) 2023-2026 The ggml authors; recoloured for a light ground |

A row about one model carries the mark of the model's maker, read from its name
(`src/lib/brandMarks.ts`); a row about a connection carries the provider's.

MLX and custom OpenAI-compatible endpoints have no mark to bundle, so they carry
neutral drawn glyphs: stacked arrays for MLX and a plug for a custom endpoint.
