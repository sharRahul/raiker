# <img src="raiker/assets/raiker-icon.png" title="Raiker Raven" alt="" width="36" height="36" align="absmiddle"> Raiker

Raiker is a local-first personal autonomous AI agent you install on your own computer: a personal AI agent for one owner. Use **Chat** for everyday work, the **Build** coding/build agent for project files, and **Design** for images and decks. **Tasks** and **Goals** carry work across sessions. Additional goal-level capabilities are planned.

You choose the models, files, and services Raiker can access. It supports local and hosted models, and actions follow the permissions and approvals you set. See [Security and privacy](docs/guide/security-and-privacy.md).

Raiker runs as a desktop app on Windows, macOS, and Linux; its desktop window, web dashboard and terminal client are available for local, single-owner use. Features without a governed executor fail closed, and hosted multi-user operation is deferred. There is no Raiker cloud account.

Raiker is designed for desktops and laptops. The browser workspace supports viewport widths of 1024 pixels and up.

## Install

**No installer has been published yet.** For now, install Raiker from source. You need Git, and `curl` on macOS and Linux; [Run from source](docs/guide/getting-started.md#run-from-source) lists what else your system may ask for.

On macOS, Linux or WSL2:

```bash
git clone https://github.com/sharRahul/Raiker.git
cd Raiker
./setup-raiker.sh
```

On Windows, run `powershell -ExecutionPolicy Bypass -File .\setup-raiker.ps1` instead of the last line.

Setup installs pinned versions of everything Raiker needs, including Python and Node.js, and ends in a window: press **Open Raiker**. Press **Add to applications** there to start it from your applications menu from then on. From a terminal, start it with:

```bash
source .tools/activate
raiker-app
```

In PowerShell, use `. .\.tools\activate.ps1` for the first line. If an installation is damaged, run setup again: it puts back what is missing.

### Releases

The first release will be `0.1.0`, on [GitHub Releases](https://github.com/sharRahul/raiker/releases), with one download per platform:

| Your computer | Download |
| --- | --- |
| Windows (Intel or AMD) | `Raiker-<version>-windows-x86_64-setup.exe` |
| Windows 11 on Arm | `Raiker-<version>-windows-arm64-setup.exe` |
| Mac with Apple silicon | `Raiker-<version>-macos-arm64.dmg` |
| Linux (x86-64) | `Raiker-<version>-linux-x86_64.AppImage` |
| Linux (ARM64) | `Raiker-<version>-linux-arm64.AppImage` |

These builds carry no Apple or Windows publisher certificate, so macOS and Windows ask you to confirm the first time you open Raiker. The release page says how, and how to check a download.

Updates are numbered `0.1.1`, `0.1.2` and so on; a major change starts `0.2.0`. An installed Raiker tells you when a new version is out. Maintainers: see [Releasing](docs/guide/releasing.md).

### Requirements

| Platform | Minimum |
| --- | --- |
| Windows | Windows 10 1809 or later, or Windows 11. Windows 11 on Arm uses x86-64 emulation. |
| macOS | macOS 26 or later |
| Linux | 64-bit distribution with glibc 2.35 or later |

Allow at least 4 GB of RAM and 2 GB of free storage. For local models, 16 GB of RAM and 20 GB of free storage are recommended. Hosted models and network services require internet access.

See [Getting started](docs/guide/getting-started.md) for first-run setup, and for choosing and checking an installer once one is published. For headless installs, see [WSL2 and VPS hosting](docs/guide/wsl-and-vps.md).

## Guides

Browse the [user guides](docs/guide/README.md) and [architecture](docs/architecture/README.md).

- [Connect a local or hosted model](docs/guide/connecting-a-model.md)
- [Set up projects, tasks, and routines](docs/guide/tasks-and-projects.md)
- [Manage permissions and approvals](docs/guide/permissions-and-runtime-modes.md)
- [Set up voice and dictation](docs/guide/voice.md)
- [Manage, update, or troubleshoot the host](docs/guide/managing-the-host.md)

## Development and license

See [Contributing](CONTRIBUTING.md) and the [local validation guide](docs/architecture/LOCAL_VALIDATION_GATE.md).

Raiker is licensed under [Apache License 2.0](LICENSE). See [NOTICE](NOTICE) for third-party notices and [SECURITY.md](SECURITY.md) to report a vulnerability.
