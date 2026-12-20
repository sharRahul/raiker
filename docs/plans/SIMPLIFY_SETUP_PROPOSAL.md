# Simpler model setup, and what else to simplify

Status: proposal, waiting for the owner's choice (2026-12-20). Nothing here is built yet.

Sources:
- Hermes Agent's own docs, read from its repository (`apps/docs/content/en`):
  `getting-started/quickstart.mdx`, `user-guide/configuring-models.md`,
  `user-guide/local-models.md` and `integrations/providers.md`.
- Claude Code's documented behaviour: sign in, a short `/model` list, permission
  modes and `/doctor`.
- A fresh Raiker instance, set up end to end in a browser with a real OpenAI key.

## What a new owner meets today

The run used a fresh workspace, account owner, and OpenAI through **An account I have**.

| Step | What happened | Why it hurts |
|---|---|---|
| Where should I think? | Three cards: *On this computer*, *An account I have*, *Decide later*. | Fine. This screen is good. |
| An account I have | The page shows *On this machine* first, then the four local rows (Local GGUF, Ollama, LM Studio, OpenAI-compatible), then the ChatGPT subscription, then **14 API-key providers**. Every provider gets its own key box, all on one long page. | The owner said "an account", and the page answers with everything. The OpenAI box is roughly the eighth card down. |
| Save the key | It worked. A banner reads *OpenAI is connected. Choose one of its models*, but the models aren't on the screen. | The next step is somewhere else on the page. |
| Choose a model | A dialog lists the provider's raw catalogue: **73 models**, unordered. *GPT-4o Mini Transcribe*, *GPT Realtime Translate* and *GPT Audio* come before any chat model, and there is no recommendation. | This is the single biggest problem. Hermes shows a curated list of agent-capable models for each provider, "not the raw `/models` dump". |
| Models page afterwards | *No default model is chosen*, with a four-step tracker (*Provider connected → Model found → Model chosen → Runs*), *Fix*, *Details and connection*, *Configure provider*, *Default models*, *Usage and spending*. | Five controls for one missing choice. |
| First real task | In the same kind of fresh workspace, *Create a file…* was refused: *writing files is turned off in Permissions*. | A new owner finishes setup and the agent still can't do the basic job. |

## What Hermes does, and what Raiker can take

1. **Setup asks one question, then uses defaults.** *How do you want to power
   Hermes?* has four answers: free start, sign in, my own key, full setup. Then
   "everything else gets its recommended default". Raiker's model step already
   has this shape; the problem is what comes after the click.
2. **The model picker has two columns.** On the left, only the providers you
   have connected. On the right, a **curated** list of agent-capable models for
   the selected provider, with filter and Switch. Adding a key is a separate
   **Keys** step.
3. **Defaults first, more only once it works.** "If Hermes cannot complete a
   normal chat, do not add more features yet." Fallbacks, routing and side-task
   models stay hidden until a plain chat works. Side tasks default to `auto`,
   which means use the main model.
4. **Local models are a single flow.** Install the runtime, then a catalogue
   priced against this machine (*Fits your GPU*, *Uses system RAM*, *Too big*)
   with one ★ recommendation, then Download, then Use. Raiker already has the
   engine and downloads, but not the "one recommended model for this machine"
   path.
5. **Importing from another agent.** Setup finds `~/.claude`, `~/.codex`,
   `~/.cursor` and similar folders and offers to import a working model. If the
   import brings one, the first choice keeps it.
6. **A recovery order.** `hermes doctor`, then `hermes model`, then `hermes setup`.
   It is printed in one place.

Claude Code does the same in its own way. You sign in, and a recommended model is
used by default. `/model` offers a few named choices, not a catalogue, and
`/doctor` checks the install.

## Proposal A: model setup in three clicks

**A1. After "An account I have", show the providers, not everything.**
- A grid of provider tiles: OpenAI, Anthropic, Google, OpenRouter, and *More…*
  for the other ten.
- Picking a tile opens **one** key box with its *where to get a key* link.
- Local servers move to the *On this computer* card, where they belong.
- The ChatGPT subscription becomes one tile, *Sign in with ChatGPT*.

**A2. After the key is saved, pick from a short recommended list on the same screen.**
- Three to five chat models for that provider, best first, each with one line
  (*Best quality*, *Fast and cheap*, *Long context*). The recommended one is
  preselected.
- **Use this model** sets it as the default and runs a one-line test reply.
- Speech, audio, realtime, embedding and image models are hidden. Today the
  dialog counts them (*22 not chat models*) but still lists them first. *Show all
  models* stays as a link for people who want it.
- The curated list is data, one small file per provider, with the live catalogue
  used to drop entries the key can't reach.

**A3. Setup ends on a working chat.**
- The last step sends *Say hello in one sentence* and shows the reply.
- If it fails, it shows what to fix in a sentence, not a reason code.

**A4. The Models page becomes one card per model in use.**
- *Default model: GPT-4.1 Mini (OpenAI) · Change*.
- Below it, *Connected accounts* and *Add an account*.
- Fallbacks, side-task models, advisor, routing, comparison and spending move
  under **Advanced** and stay closed until a default model works.
- The four-step tracker shows only when something is wrong, with one button.

**A5. On this computer: one recommended model.**
- When there is no Ollama or LM Studio, offer **Get a recommended model**: the
  existing llama.cpp engine plus one model that fits this machine, with
  download size and fit shown.

**A6. Import a model from Claude Code, Codex or Ollama if one is found.**
- Offered on the first screen, with a preview.
- Keys are copied only if the owner ticks that box.

## Proposal B: other places to simplify

Each item names the reference it comes from.

| # | Today | Simpler | From |
|---|---|---|---|
| B1 | Three overlapping controls decide whether Raiker asks: **postures** (Ask first / Work in the sandbox / Read-only), **approval modes** (Work in sandbox / Manually approve / Accept edits / Decline, don't ask) and the chat **profile chip** (Careful / Standard). | One **mode** menu in the composer: *Ask before changes · Accept edits · Plan (read-only) · Unattended*. Postures and profiles stay as presets behind *Advanced*. | Claude Code's permission modes (Shift+Tab) |
| B2 | Capabilities such as writing files start **off**, so a new owner's first edit is refused. | Setup's last step offers *Let Raiker edit files in this project (asks first)*, on by default and undoable. Commands, network, git and sending keep their current defaults. | Hermes recommended defaults; Claude Code can edit files after asking |
| B3 | Setup has four steps (Account, Model, This machine, Posture). | Two steps (account, then model), followed by a working first chat. *This machine* and *Posture* move into a "next" checklist on Home. | Hermes quickstart: get one chat working first |
| B4 | A refusal links to Permissions, where the owner looks for the right row among 67 capability gates. | The refusal card offers **Turn on file writing** in place, behind the same confirmation. | Claude Code asks at the moment it's needed |
| B5 | Many places to look when something breaks: Diagnostics, Health and Models' *Fix*. | One **Check Raiker** button (and `raiker doctor`) that runs model, permissions, sandbox and storage checks and shows a fix for each problem. | `hermes doctor`, Claude Code `/doctor` |
| B6 | Switching model mid-chat goes through the Models page. | `/model` in the composer opens the short list (A2) for this conversation. | Hermes and Claude Code `/model` |
| B7 | The Approvals page and the conversation card both show the same decision. | Approvals becomes the history plus a list that jumps back to the conversation. You decide in the conversation; only critical decisions (password) are made on Approvals. | Claude Code decides inline |

## What does not change

- Critical actions always ask.
- `.git` and `.raiker` stay protected, and nothing is written outside the
  workspace.
- MCP approval stays per tool.
- Keys stay encrypted and out of logs.
- Nothing leaves the machine unless the owner chooses it.
- The B2 default is about *asking*, never *running without asking*.

## Suggested order

1. A2 (the curated list) and A1 (provider tiles): the biggest gain for the least
   code.
2. A3 and B2: setup ends on a chat that works and can edit.
3. A4: a calmer Models page.
4. B1, B6, B7: the one-mode composer.
5. A5, A6, B3, B4, B5.

## Status (2026-12-20)

| Item | State |
|---|---|
| A1 provider tiles, A2 recommended short list | Done |
| B6 `/model` | Already in the composer (`/model`) |
| B7 decide inline | Done, and further than proposed: file **Edit first** (**Apply my version**) and critical step-up (password or code) happen on the card. Approvals keeps the record; a waiting decision from a conversation shows **Open the conversation** rather than decide buttons. |
| Accept edits mode | Done (fourth approval mode) |
| B1 one mode menu | Done: the composer chip lists the four modes; Careful/Standard/Within limits fold under them |
| B2 file editing in setup | Done: ticked by default; turns on the switches only, so every change still asks |
| B4 turn on from the refusal | Done: the refused row offers **Turn on …** behind a confirmation; step-up permissions link to Permissions |
| A3 working chat | Done: the start screen's **Say hello** sends a test message; the reply, or what to fix, opens in Chat |
| A4 calmer Models page | Done in part: the page already leads with one card for the model in use; the readiness tracker now names only the step that is blocked, with one button, and folds the rest |
| A5 one recommended local model | Done in part: with no local server running, **Get a recommended model** shows the size that fits this machine and opens the Hugging Face download. It does not yet pick a specific model file |
| A6 import from other agents | Done in part: Codex and Claude Code settings are read for provider and model, offered on the first screen. Keys are never copied; the owner pastes one into Raiker's store |
| B3 two-step setup | Done: *Account · Model*; device, voice and the installation check left first run |
| B5 Check Raiker | Done: one button on Diagnostics (Home links to it once) checks the installation, this computer, the default model, file editing and the sandbox, each with one fix; `raiker doctor` was already there |

## Performance findings

Measured from `npm run build`:

- The entry bundle was 1,014 kB (317 kB gzip), because `App.svelte` imported
  `BuildView` (4,200 lines) eagerly even though it renders only after a visit
  to Build. Build now loads on first visit: the entry is 858 kB (269 kB gzip),
  15% less on every first load.
- `ChatView` and `WorkbenchView` stay in the entry: they are the landing pages.
- The speech engine (onnxruntime) already loads only when voice is used.
- The stylesheet is one 262 kB (43 kB gzip) file; splitting it per view is the
  next candidate.
- Turn latency is not measured here: it is dominated by the model provider.
