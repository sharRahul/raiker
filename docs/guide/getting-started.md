# Getting started

## Install the desktop app

**No installer has been published yet.** For now, [run Raiker from source](#run-from-source):
one command installs everything it needs. The steps below apply from the first release.

Raiker is a desktop application for Windows, macOS and Linux. The installer
carries everything Raiker needs, including its own engine: there is nothing
else to install first, and no terminal.

1. Download the installer for your computer from the
   [Raiker releases](https://github.com/sharRahul/Raiker/releases):

   | Your computer | Download | Then |
   |---|---|---|
   | Windows 10 (1809+) or 11, Intel/AMD | `Raiker-<version>-windows-x86_64-setup.exe` | Open it, choose where to install (your user folder by default), finish. No administrator password is asked for. |
   | Windows 11 on Arm | `Raiker-<version>-windows-arm64-setup.exe` | The x86-64 program under another name; Windows runs it under its built-in emulation. There is no native Arm build yet. |
   | Mac with Apple silicon (macOS 26 or later) | `Raiker-<version>-macos-arm64.dmg` | Open the `.dmg` and drag **Raiker** into **Applications**. |
   | Linux x86-64 (Ubuntu 22.04+, Debian 12+, Fedora 36+) | `Raiker-<version>-linux-x86_64.AppImage` | Mark it executable (file properties) and open it. |
   | Linux ARM64 | `Raiker-<version>-linux-arm64.AppImage` | The same, on an ARM64 machine. |

   Each release carries exactly one download per platform, with
   `SHA256SUMS.txt` beside them. To check a download, run
   `sha256sum --check --ignore-missing SHA256SUMS.txt` on Linux or macOS, or
   compare `Get-FileHash <file>` with its line on Windows. The `.msi`, `.deb` and `.rpm` packages are
   built and tested on every release run but are not attached to the release;
   to make one for a managed install, see
   [Releasing](releasing.md#building-installers-locally).

2. Open **Raiker** from your applications menu, Start menu or Launchpad. The
   first time, **Raiker Setup** finishes the installation (below).
3. Create your local account and follow the guided setup ([First run](#first-run)).

### What your computer needs

| | Minimum | Comfortable |
|---|---|---|
| Memory | 4 GB | 8 GB with a hosted provider; 16 GB or more for local models |
| Free storage | 2 GB | 20 GB or more if you will download local models |
| Graphics | Not required | An NVIDIA, AMD or Intel GPU, or Apple silicon, speeds up local models |

On Linux, running commands also needs Bubblewrap (`sudo apt install bubblewrap` or
`sudo dnf install bubblewrap`). Chat works without it. Intel Macs are not supported.

### What the installer does and does not do

- Installs the application files only: on Windows into
  `%LOCALAPPDATA%\Programs\Raiker` for your account, on macOS into
  Applications. On Linux the AppImage runs from wherever you keep it; a `.deb`
  or `.rpm` you built yourself installs into `/opt/Raiker`.
- Adds Start-menu and desktop shortcuts (Windows) or an applications-menu entry
  (Linux).
- **Checks this computer before installing anything.** The Windows installer's
  *Checking this computer* page shows the Windows version, 64-bit, memory and
  free space for the program and for your data, each with ✔, ! (works, with a
  limit worth knowing) or ✖ (not met, with its fix); with a ✖ it will not
  continue, and a silent install (`/S`) exits with code 2 instead. The `.deb`
  and `.rpm` packages check memory before unpacking; the AppImage and the Mac
  app are checked by **Raiker Setup** on first open (below). macOS refuses
  versions before 26 itself.
- Downloads nothing, creates no account, connects no model and makes no backup.
  Those happen in setup, when you choose them.

### Raiker Setup: finishing the installation

The first time you open Raiker — and after each update — a **Raiker Setup**
window finishes the installation before Raiker itself opens. On a Mac or with
an AppImage, where copying the app is the whole install, this is the
installation step. Press **Set up**:

1. **Checking this computer** — operating system, architecture, memory,
   processor, graphics acceleration (never required), free storage, network
   route (no packet is sent), and how provider keys will be protected. Each
   result is listed as it is found; a requirement that is not met stops setup
   and names its fix. Nothing is created yet, so there is nothing to clean up.
2. **Starting Raiker** — your encrypted data
   folder is created and Raiker starts, reachable only from this computer.
3. **Verifying** — the encrypted store opens, text search
   works, and the interface is served.

Each step shows how long it is taking; **Show details** shows the live log,
which is also written to `logs/setup.log` in Raiker's shell profile
(`%APPDATA%\Raiker`, `~/Library/Application Support/Raiker` or
`~/.config/Raiker`). If a step fails you get one plain sentence, **Try again**,
**Open logs** and **Quit** — nothing in it deletes your data. Then **Open
Raiker** takes you to the account screen. If Raiker later fails to start, the
same window opens to check it again; you can also run it yourself by starting
Raiker with `--repair`.

Your data lives outside the application, in `%LOCALAPPDATA%\Raiker`,
`~/Library/Application Support/Raiker` or `~/.local/share/raiker`, so
reinstalling or updating never touches it.

## Run from source

Until the first release this is how everyone installs Raiker; afterwards it is for
contributors. One command installs everything
it needs, at the versions this repository records. You need only Git, and `curl`
on macOS and Linux.

The dashboard and terminal client support local single-user operation. Hosted
multi-user, dedicated mobile, and IDE clients are not part of the current
release. To build this platform's installers from a checkout, see
[Releasing](releasing.md#building-installers-locally).

### Install from source

On macOS, Linux or WSL2:

```bash
git clone https://github.com/sharRahul/Raiker.git
cd Raiker
./setup-raiker.sh
source .tools/activate
raiker-app
```

On Windows, in PowerShell:

```powershell
git clone https://github.com/sharRahul/Raiker.git
cd Raiker
powershell -ExecutionPolicy Bypass -File .\setup-raiker.ps1
. .\.tools\activate.ps1
raiker-app
```

To start Raiker from your applications menu instead, press **Add to applications**
when setup finishes, or run `.venv/bin/raiker-app desktop install`
(`.venv\Scripts\raiker-app.exe desktop install` on Windows) once.

`activate` puts this checkout's `raiker` commands, Python and Node.js first in the
current terminal only. Run it in each new terminal; `deactivate` undoes it.

Setup does this, in order:

1. Downloads uv and Node.js into `.tools/` and Python into uv's own folder. The
   uv and Node.js downloads must match the checksums in
   `scripts/toolchain-lock.json`, or nothing is installed. Your own Python and
   Node.js are not used or changed.
2. Installs the exact Python packages in `uv.lock` into `.venv/`.
3. Installs and builds the dashboard and Raiker's desktop window.
4. Builds the sandbox runner, which Build needs to run commands. Setup downloads a
   pinned, checksum-checked Rust into `.tools/` for this, about 100–125 MB and 450 MB
   unpacked. It does not use or change a Rust you already have.
5. Checks that Raiker starts, and that it can make and open an encrypted database.

Run setup again after `git pull`, or when something is wrong with the installation. A
step is skipped only while what it reads has not changed and every file it made is
still there, whole. `./setup-raiker.sh --check` says what needs setup and changes
nothing. `./setup-raiker.sh --repair` downloads and builds everything again. None of
them touches your conversations, settings or other data.

The desktop window's own parts come first. Then **Raiker Setup** opens and shows the
rest: each step, the time so far and what the installer is doing. **Show details** has
the full output. If a step fails, the window says why; press **Try again** and finished
steps are skipped. When it is done, press **Open Raiker**. You can close the terminal
once the window is open.

Setup stays in the terminal over SSH, with no display, with `--no-desktop` or
`--terminal`, and if the window does not open. One line then shows the same progress:

```text
✓ [7/9] Web packages (2s)
  [8/9] Web build (3s)  transforming...
```

There, a failed step shows the end of its output. The full output of the last run is
in `.tools/setup.log`.

Setup does not use `sudo` or edit your shell's start-up files.

Rust needs a C compiler, which setup cannot install without an administrator. If there
is none, setup skips the runner, finishes, and shows the command for your computer. Run
it, then run setup again:

| Computer | Command |
|---|---|
| macOS | `xcode-select --install`, then **Install** in Apple's window. If it says the tools are already installed, delete `/Library/Developer/CommandLineTools` first. |
| Ubuntu, Debian | `sudo apt-get install build-essential` |
| Fedora | `sudo dnf install gcc` |
| Windows | `winget install Microsoft.VisualStudio.BuildTools --override "--wait --passive --add Microsoft.VisualStudio.Workload.VCTools --includeRecommended"`, a download of several GB |

| Option | What it does |
|---|---|
| `--dev` | Also installs the test and lint tools. Contributors need this. |
| `--no-desktop` | Skips the desktop window, for a server or WSL2. |
| `--terminal` | Stays in the terminal instead of opening the window. |
| `--verbose` | Stays in the terminal and shows every line the installers print. CI always does this. |
| `--check` | Lists what is out of date, without updating it. |

### Update a source install

Quit Raiker, then run the same command after `git pull`. It skips what has not
changed:

```bash
git pull
./setup-raiker.sh
```

An existing `.venv` that works is kept, with any packages you added, such as
Raiker's voice packages. If it is older than Python 3.11 or does not start, setup
stops and asks you to rename or delete it.

### If setup stops

| Message | What to do |
|---|---|
| *does not match its pinned checksum* | The download was changed or cut short. Run setup again; if it repeats, a proxy may be replacing the file. |
| A line starting with `✗` | That step failed. Read the output above it, or `.tools/setup.log`, then run setup again; finished steps are skipped. |
| *Could not download* | Check the connection or proxy settings, then run setup again. |
| *The existing .venv …* | Rename or delete the `.venv` folder, then run setup again. |
| *WinError 32*, or access denied on `raiker-app.exe` | Raiker is running. Run `raiker-app quit`, then setup again. |

### Without the script

Use Python 3.11 or newer and Node.js 24 or newer. With
[uv](https://github.com/astral-sh/uv) installed:

```bash
uv sync --frozen --extra dev
npm --prefix web ci && npm --prefix web run build
npm --prefix desktop ci && npm --prefix desktop run build
(cd desktop && node node_modules/electron/install.js)
python scripts/build_native_runner.py    # needs Rust and a C compiler
```

`python -m pip install -e ".[dev]"` also works, but installs the newest versions
allowed instead of the recorded ones. If pip downloads the same package over and
over, it is running on Python older than 3.11.

### Start at sign-in

```bash
raiker-app service install
raiker-app service status
```

This registers a user LaunchAgent on macOS, a `systemd --user` unit on Linux, and
a sign-in entry on Windows, not a system service. Keep the checkout and `.venv`
where they are, or uninstall and reinstall the service after moving them.

`raiker-app --print-paths` shows where your data is kept: by default
`~/Library/Application Support/Raiker` on macOS, `$XDG_DATA_HOME/raiker` on Linux
and `%LOCALAPPDATA%\Raiker` on Windows.

A package you build yourself with the release tool has no publisher signature,
so macOS and Windows ask you to confirm it the first time.

## Run

```bash
raiker-app
```

`raiker-app` is the primary application command. It starts Raiker on loopback
and opens it in **Raiker's own desktop window** — a native window with its own
menu, shortcuts and notifications. Add `--browser` to open your default browser
instead; if the window is not available, `raiker-app` says why and opens the
browser for you. See [The desktop window](managing-the-host.md#the-desktop-window).
By default it uses the normal
application-data directory for your platform. Passing `--workspace .` instead
keeps runtime state in `.raiker/` inside the repository. Use the same workspace
for every lifecycle command, including background startup:

```bash
raiker-app --workspace . service install
raiker-app service status --workspace .
raiker-app status --workspace .
```

To open Raiker from your applications menu instead of a terminal:

```bash
raiker-app desktop install
```

That adds a launcher — an entry in the applications menu on Linux, the Start
Menu on Windows, `~/Applications` on macOS — which starts Raiker if it is not
running and opens its window. Everything is written under your own home
directory. `raiker-app desktop uninstall` removes it.

Once Raiker is running it also has a system-tray icon: status, Open Raiker,
Pause or Resume, Restart, Quit.

Run `raiker-app --help` for pause, resume, quit, service, desktop, update, and
uninstall commands. [Managing the Raiker host](managing-the-host.md) explains
what each command changes, where instance data lives, and how to keep or export
it.

For explicit server control without the application lifecycle wrapper, use
`raiker-web`:

```bash
raiker-web --workspace . --no-browser
```

It binds `127.0.0.1:8765` by default and serves both the API and the built SPA.
Open <http://127.0.0.1:8765>.

Useful flags:

| Flag | Purpose |
|---|---|
| `--workspace PATH` | Where runtime state lives (`.raiker/` inside it). Use a throwaway path to try Raiker without touching a real project. |
| `--port N` | Bind port (default `8765`). |
| `--proxy-socket PATH` / `--proxy-port N` | For this start, a listener for a reverse proxy on the same machine; every request there is remote and needs a password and a code. Usually set in **Settings → Security → Remote access** instead. See [Remote access](managing-the-host.md#remote-access). |
| `--private-host ADDR` + `--private-port N` + `--tls-cert`/`--tls-key` | For this start, an HTTPS listener on a private or VPN address. Two-step sign-in must be on. |
| `--no-browser` | Do not auto-open a browser. (`raiker-app --no-browser` opens neither the window nor a browser.) |
| `--ui-dir PATH` | Serve a dashboard build from elsewhere. |

There is also a terminal client:

```bash
raiker
```

The terminal client draws a status line above the prompt. To replace it with
your own, as Claude Code's `statusLine` does, create `.raiker/statusline.json`
in the workspace:

```json
{"statusLine": {"type": "command", "command": "~/bin/my-status.sh", "padding": 0}}
```

The command gets the session as JSON on stdin (`model`, `workspace`,
`context_window.used_percentage`, `cost.total_duration_ms`, plus a `raiker`
block) and prints the line. It must finish within 2 seconds; at most 3 lines
of 400 characters are shown. If it fails or prints nothing, the built-in line
is drawn. A symlinked `statusline.json` is ignored. The command is run directly,
not through a shell, so put pipes and redirections in a script and point
`command` at it.

## First run

The lock screen greets you with **"Hello! I am Raiker."** and a **Create a User
Account** form — username, password, confirm password. This creates the local
**owner principal**; there is no cloud account and nothing leaves the machine.

Two things to know:

- **The session token is held in memory only, never in `localStorage`.** A page
  reload returns you to the lock screen. That is deliberate.
- On a fresh workspace the dashboard shows **"No model is selected yet, so the
  runtime will refuse the turn until you choose one."** That is your next step:
  [Connecting a model](connecting-a-model.md).

### The screens after the account

Setup is a short conversation, and it runs once. Raiker asks, you answer with
a card's buttons, and each answered step stays above the next one. It can be
left at any step and resumes where it stopped; **Skip setup** is always at the
top and opens a plain new chat. It is a focused screen of its own, without the
app's navigation; a link in it (such as **Advanced setup**) opens the app, and
setup resumes at your next sign-in until it is finished. The progress line reads
two steps, *Account · Model*, and setup ends on a working chat. Checking this
computer and the installation is not a setup screen any more: Home offers
**Check Raiker** once, and Voice is in **Settings**.
Nothing secret is ever typed into the conversation: an API key goes in the
provider card's own secure field.

| Step | What it is |
|---|---|
| **Account** — your name | *Hi, I'm Raiker. Two short steps: you and a model. Then we do something useful. What should I call you?* The name is saved where **Settings → General** (Account) keeps it, and Home and Chat greet you with it. **Skip** keeps the name your account already has. |
| **Model** | *Where should I think?* Three answers. **On this computer** names one model this device can run and opens the local runtimes; **An account I have** opens the hosted providers (Anthropic, OpenAI, Google and others), each with its own secure key field; **Decide later** moves on, and Chat asks for a model when you first send. When a runtime on this machine already names a model, or an account is already connected, it is recommended there. The one offered first can use tools; **Choose from** lists the rest and says which only answer. The model you choose is checked with one request. If it does not answer, **Test … again** asks it once more, for when its app was only closed; if Raiker could not ask, **Test again** and **Continue without a test** are offered. If a choice cannot be saved, setup stays where it is and keeps what you typed. A model you already chose as the default on Models counts as your choice. Once a connected provider has listed its models, the foot of the step reads *Choose a default model to continue* beside **Continue**, which waits until you pick one (from a provider's **Choose a model**) and then saves it and opens the next step; with a default already chosen, **Continue** is ready at once. **Decide later** stays at the foot only while no connected provider has a model to choose. When Codex or Claude Code on this computer is set to a model, a **Found on this computer** card offers it: **Use** opens that provider's key box. Raiker reads only which model is set, never a key. **On this computer** opens with one [named model for this machine](connecting-a-model.md#ollama-found-running-chosen-once-kept-checked), its download size and the memory it needs; one button downloads it, tests it and makes it your default. **Advanced setup** opens [Models](connecting-a-model.md); you do not need it to finish. |
| **Model** — how I'll ask | *Here is how I'll work for you.* Two cards. **How I'll ask**: *I'll research and prepare on my own. I'll ask before I send, delete, pay or share anything.* — then a choice of posture: **Ask first**, **Work in the sandbox** (selected when its measured boundary and saved policy permit it) or **Read-only**, applied on **Continue** the way [Permissions](permissions-and-runtime-modes.md#postures) applies it, and changeable there any time. A **Let Raiker edit files in this project** box, ticked by default, turns on writing files, applying patches and checkpoints; every change still asks first, and Permissions can turn it off. A **Set up for Chat** box, off by default, turns on memory, notes, tasks, reminders and saving files ([Set up for Chat](permissions-and-runtime-modes.md#set-up-for-chat)). **Where your data goes**: requests go only to the model you choose and the providers you connect; when the model you chose runs off this device it names where its requests go. To keep every request on this device, choose a model that runs here ([FIXED-947](../plans/FIXED_ITEMS.md#fixed-947--local-only-was-a-setup-answer-nothing-enforced-was-bug-345)). No service asks to be connected here: connections are made when a task needs them. |
| **Start** | *You're set. What should we do first?* — or, when you deferred the model, *Setup is saved. Chat and Build need a model before they can answer.* with **Choose a model**. **Say hello** sends *Say hello in one sentence.* to check the model answers, and the reply (or what to fix) opens in Chat. Or type a first task, or use one of four starters (*Summarise a document*, *Plan my week*, *Fix a bug in a repository*, *Make an image*). The first message opens Chat and that conversation is kept in Chats as *Getting started*. **Go to Home** finishes without sending anything. |

**Work in the sandbox** is offered only after the command sandbox's probe
passes, not merely after installation. It is selected by default when measured
enforcement and the saved approval policy permit it. An explicit Ask-first
choice remains available. Preparation runs in a disposable task copy in Chat,
Build and Design; applying changes to the real project and consequential
actions require their own authority. See
[approval policies](permissions-and-runtime-modes.md#what-approved-means).

Backup is offered on the last step as optional setup rather than asked for
before your first turn, and nothing claims a backup exists until Raiker has
written and verified an encrypted snapshot. Once setup is complete it does not
appear again on its own; **Settings → General → Run setup again** reopens it on
the model step, keeping every choice you already made.

### Unlocking, afterwards

**Unlock Raiker** is the action on the lock screen, and the only one you need.
Beneath it: **Create a User Account**, which adds another account to *this*
Raiker, **Forgot password?**, and **Use or create another instance**. The last one is not
shown on a phone or tablet.

That last one is a different thing from the first, and the screen now says so
before you take it: a separate instance has its own workspace, its own models and
its own memory, shares nothing with the one you are unlocking, and opens in its
own tab. It used to be labelled *Create a User Account* too — the same words as
the control above it — so the only way to learn that it left this instance was to
press it.

## What you get

Destinations are split by how often you go to them. The sidebar carries the
work; everything you set up once lives behind **More** in the top bar.

| Where | Group | Destinations |
|---|---|---|
| Sidebar | — | Home, Chat, Build, Design, Work, Memory |
| More | Recent | the last few places you opened, newest first |
| More | Review | Approvals |
| More | Connect | Models, Connections |
| More | Settings | Settings itself, Permissions, and every Settings section as a direct link |
| More | Diagnostics | Diagnostics |

More is grouped by what you come to do — review something, connect Raiker to
something, change a setting — with diagnostics last. Help is not a page: the
**?** in the top bar opens a panel beside whatever you are on, starting on the
article for that page, with search over every article; **Escape** closes it and
the page underneath stays where it was. Old `#/guide` links open the panel. It has no search
box of its own: **Search everything** at its top opens the
command palette (`Ctrl K`, `⌘K` on a Mac), which finds every page and every
Settings section by name, and also your chats, tasks and memories — with
filters (*All · Chats · Tasks · Memories · Settings · Help*) to narrow it to
one kind. **More** shows your current page and opens a list of pages and settings.

The settings **cog** in the top bar opens this dropdown. **Settings** leads its
settings group; the other groups still provide quick access to the less frequent
pages. Search remains in the command palette.

**Home** is one column. It opens with a greeting for your time of day and a
composer: what you type there, and any file you add with **+ → Upload a file**,
opens a new chat and is sent from Chat. On a first day, with nothing in the
workspace yet, four starters sit under it. Below are **Continue where you left
off** — the one thread that moved most recently, with its next step and
**Continue** (**All chats** lists the rest) — then what needs you, with at
most one decision shown and **View all** for the others, what is
running or waiting now (**Running now**, five at most, then **Show all**), and **This week** — the tasks and goals finished
in the last seven days, by name. After an update, one line says so with **What's new**; **Dismiss** removes
it. **Approvals** is a counted button
in the top bar, visible from every page, because a decision waiting on you is
the work, arriving many times a day, while Permissions and Models are configured
once and revisited; More lists it under **Review** too.

**Needs your attention** on that board means exactly that. A run that is running
is progress and stays on the board below with its Stop control; what reaches the
rail is work that will not move again until you act — a run waiting on an
approval, or a paused one — along with approvals themselves and any runtime
readiness problem, each named with the action that fixes it (*No default model
is chosen · Choose a model*). A backup is recommended there only when there is
none, or the newest verified one is a week old. Below those, the rail lists what else is waiting on you from
each part of Raiker's own record — memories it proposed, a channel delivery that
did not arrive, an MCP tool held for your review, a containment signal — each
with the one place to resolve it. An item goes away when that part of Raiker
says it is resolved; a part that could not be read is named rather than taken
as clear.

**"Nothing needs you right now" is a claim about all three, and it is only made
when all three were read.** If Raiker cannot read its own readiness it says so
and names the gap — *No approvals are waiting and no work is blocked. Raiker
could not read its own readiness, so this is not an all-clear* — rather
than counting an unread check as zero problems. A readiness claim nobody checked
is worse than no claim, because you would act on it.

**Work → Chats** holds saved conversations and routine work threads. Open a
chat's record there to inspect its turns and execution evidence. Older Sessions
links still work, but Diagnostics no longer has a Sessions tab.

**The interface is deliberately quiet.** Pages open with their content, not a
sentence about it: a page's one-line description is its title's tooltip, the
way into its help article is the **?** in the top bar, and an empty list shows
its title and the action that fills it. Pages that answered one question are one page
with tabs — **Work** holds Chats, Tasks and Projects; **Memory** holds the
Knowledge Map; **Connections** holds messaging Channels. A page that lists
things is a list on the left with the chosen item's detail beside it, and
adding something is one dialog — **Add connection**, **Add channel**, **Add
model** — rather than a catalogue on the page.

Five destinations are tabbed, and Settings has its own rail:

| Destination | Tabs |
|---|---|
| Work | Chats, Goals, Tasks, Projects, Library |
| Memory | Overview, Memories, Suggestions, Sources, Controls (the map opens from Memories) |
| Connections | Services, Channels, Advanced (MCP servers, Skills, Hooks, Plugins) |
| Diagnostics | Overview, Audit log, Recovery, Work in action, Notifications |
| Settings | General, Personalisation, Notifications, Security, Privacy, Execution profiles, Web access, Advanced (Runtime, Model serving, Usage and spending), About & updates |

Old links to the pages these absorbed still resolve and open the right tab —
`#/tasks` opens Work on Tasks, `#/brain` opens Memory on Map, `#/messaging`
opens Connections on Channels, `#/extensions?tab=mcp` opens Connections →
Advanced on MCP servers — and so does the path form, `#/extensions/mcp`. Models
is one page; its old tab addresses open the matching part of it or of
**Settings → Advanced**.

The top bar is a row of icons: search, help, the notification bell, the settings
cog (**More** — Settings and every destination that is not on the sidebar), the
host, and the **STOP** switch. Point at one to read its name. The dot on the host
icon is green while Raiker is running; when it is paused or not answering, the bar
says so in words.

**STOP** is quiet while nothing is running: an icon, in the row with the bell
and More. When work is under way it turns red and states how many tasks it
would reach, and pressing it requests cancellation of every task that is queued,
running, paused, or waiting for your approval, at the next safe boundary. It is
governed and audited — not a force-kill. It is in the same place, and one press
from the same dialog, whether or not anything is running: with an empty queue it
says so immediately rather than asking you to confirm a stop that would reach
nothing.

In **Settings → Personalisation → Raiker icon**, **Follow theme** pairs the ivory
tile with light mode and the navy tile with dark mode. **Always light** and
**Always dark** keep the icon independent of the theme. Choose **Save changes**
to keep it on this device. Installed shortcuts may retain their original artwork.

The theme is a preference rather than a shell control, and lives in
**Settings → Personalisation**. Theme, density and typeface show as soon as you
choose them and are kept when you press **Save changes**; **Discard changes**,
or leaving with them unsaved, puts back what you had. The theme and the
accent colour (blue, green, violet or rose) are kept on this device. In the dark
theme, Blue keeps gold main buttons; the other colours apply to buttons too. None of them changes Raiker's instructions, personality or what it may
do.

Settings keeps your edits until you press **Save changes** or **Discard
changes**, across all of its sections. If you leave Settings for another page
with an edit unsaved, Raiker asks first, and staying keeps the edit where it
was; reloading or closing the tab gets your browser's own *Leave site?* prompt.

Two tabs can have Settings open at once without one undoing the other. A save
from a page opened before another save is merged when the two changed different
settings — the page says *One setting changed elsewhere since this page opened
was kept as it was* — and refused when both changed the same one: *Not saved: a
setting you changed here was also changed somewhere else*. Your edits stay on
the page; **Show the newer settings (drops these edits)** loads what was saved.

The browser workspace supports desktop and laptop viewports from 1024 px wide. From 1024 to 1279 px the sidebar starts as an icon rail. On wider windows the full sidebar opens by default. Use the top bar to expand or collapse it. The sidebar and workspace scroll independently.

Continue with [Connecting a model](connecting-a-model.md). For a tour of every
destination and its evidence views, see
[Dashboard and observability](dashboard-and-observability.md).
