# Raiker

Raiker is a local-first personal autonomous AI agent you install on your own computer: a personal AI agent for one owner. Use **Chat** for everyday work, the **Build** coding/build agent for project files, and **Design** for images and decks. **Tasks** and **Goals** carry work across sessions. Additional goal-level capabilities are planned.

You choose the models, files, and services Raiker can access. It supports local and hosted models, and actions follow the permissions and approvals you set. See [Security and privacy](docs/guide/security-and-privacy.md).

Raiker runs as a desktop app on Windows, macOS, and Linux; its desktop window, web dashboard and terminal client are available for local, single-owner use. Features without a governed executor fail closed, and hosted multi-user operation is deferred. There is no Raiker cloud account.

Raiker is designed for desktops and laptops. The browser workspace supports viewport widths of 1024 pixels and up.

## Install

Download the installer for your platform from [GitHub Releases](https://github.com/sharRahul/raiker/releases), then follow the setup wizard. The desktop installer includes the Raiker engine.

| Platform | Minimum |
| --- | --- |
| Windows | Windows 10 1809 or later, or Windows 11. Windows 11 on Arm uses x86-64 emulation. |
| macOS | macOS 12 or later |
| Linux | 64-bit distribution with glibc 2.35 or later |

Allow at least 4 GB of RAM and 2 GB of free storage. For local models, 16 GB of RAM and 20 GB of free storage are recommended. Hosted models and network services require internet access.

See [Getting started](docs/guide/getting-started.md) for installer selection, checksums, and first-run setup. For headless installs, see [WSL2 and VPS hosting](docs/guide/wsl-and-vps.md).

## Guides

Browse the [user guides](docs/guide/README.md) and [architecture](docs/architecture/README.md).

- [Connect a local or hosted model](docs/guide/connecting-a-model.md)
- [Set up projects, tasks, and routines](docs/guide/tasks-and-projects.md)
- [Manage permissions and approvals](docs/guide/permissions-and-runtime-modes.md)
- [Set up voice and dictation](docs/guide/voice.md)
- [Manage, update, or troubleshoot the host](docs/guide/managing-the-host.md)

## Development and license

Building from source requires Python 3.11+, Node.js 24+, and Git. The `raiker-app` command launches the desktop app. See [Contributing](CONTRIBUTING.md) and the [local validation guide](docs/architecture/LOCAL_VALIDATION_GATE.md).

Raiker is licensed under [Apache License 2.0](LICENSE). See [NOTICE](NOTICE) for third-party notices and [SECURITY.md](SECURITY.md) to report a vulnerability.
