# Releasing Raiker

This page is for maintainers. It explains how the desktop installers are built
and tested, how a release is published, and the rules that keep updates
safe. The decisions behind it are in
[ADR-0003](../adr/ADR-0003-desktop-distribution.md).

## What a release contains

| Target | Runner | Files |
|---|---|---|
| `windows-x86_64` | `windows-2022` | `Raiker-<v>-windows-x86_64-setup.exe`, `Raiker-<v>-windows-x86_64.msi` |
| `macos-arm64` | `macos-26` | `Raiker-<v>-macos-arm64.dmg`, `.zip` |
| `linux-x86_64` | `ubuntu-22.04` | `Raiker-<v>-linux-x86_64.AppImage`, `.deb`, `.rpm` |
| `linux-arm64` | `ubuntu-22.04-arm` | `Raiker-<v>-linux-arm64.AppImage`, `.deb`, `.rpm` |

Windows on Arm uses the x86-64 installer under emulation; CI tests that on a
`windows-11-arm` runner. Beside the five
downloads a release carries `SHA256SUMS.txt`. The other formats stay in the run's
artifacts.

The list of targets is code: `raiker.app.desktop_release.DESKTOP_TARGETS`.
`tests/test_desktop_release.py` fails if the workflow matrix, the
electron-builder file names or the target list disagree.

## What CI proves for every change

`.github/workflows/desktop-package.yml` runs on pull requests that touch the
desktop, the host's app layer, dependencies or the workflow itself, and on
`main`. On each target's own runner it:

1. installs the hash-locked build environment (`requirements/release-build.txt`)
   and builds the governed-command runner;
2. runs `scripts/build_desktop_app.py`, which freezes the host, writes
   `installation.json`, **smoke-tests the frozen host**, compiles the window and
   packages it with the pinned electron-builder; on macOS it then reads every
   program and library in the app and refuses one that needs a newer macOS than
   Raiker supports (`raiker/app/macos_minimum.py`);
3. checks the checksums;
4. **installs** the package as an owner would (NSIS silently per user; the
   `.dmg`'s app into `~/Applications`; the `.deb` through apt), then
   smoke-tests the installed host from an empty profile with
   `python -m raiker.app.desktop_smoke`, and on Linux the AppImage too;
5. opens the **installed window**, reaches first run, and completes the whole
   onboarding (`desktop/e2e/packaged-live.spec.ts`,
   `packaged-onboarding-live.spec.ts`);
6. **uninstalls** and checks the application is gone and the owner's data is
   kept; on Windows x86-64 it also installs, smoke-tests and removes the MSI.

The run summary is a per-target acceptance table; each target's artifact holds
its installers and the evidence files (`smoke-*.txt`, `uninstall-*.txt`,
screenshots). Python on the runner is build tooling and test harness only; the
installed product never uses it.

### The oldest macOS

Raiker supports macOS 26 and later. The number is stated once, in
`raiker/app/macos_minimum.py`; a test fails when the documents,
`desktop/electron-builder.yml` or the build runner disagree. The app is built on
that version, so it is also installed and tested there. To change it, change the
constant and what the test then names. It cannot go below what the parts need:
Electron needs macOS 13 and NumPy, at the locked version, 14.

## Speed targets

Check these on the release candidate. The measurements are in the
[live test record](../architecture/WEB_APP_LIVE_TEST.md#result--2026-12-30-release-readiness).

| What | Target | Measured on Apple silicon, 2026-12-30 |
|---|---|---|
| Host answers, first start | 5 seconds | 3.6 to 3.9 |
| Host answers, later starts | 2 seconds | 1.4 |
| Idle processor use | under 1% of one core | 1.1% over 30 minutes, just over |
| Idle host memory | under 500 MB | 304 MB, falling to 136 |
| Moving between Settings tabs | 300 ms | 204 at most |
| Dashboard requests, 95th percentile | 200 ms | 111 at most, except Health's list, 317, which starts the command sandbox to measure it |
| Scrolling a 1,000-message chat | no dropped frames to notice | 17 ms a frame |
| Memory over 24 hours | no growth | not measured |

## Building installers locally

On the platform you are building for:

```bash
./setup-raiker.sh --dev        # Windows: .\setup-raiker.ps1 --dev
source .tools/activate         # Windows: . .\.tools\activate.ps1
python scripts/build_desktop_app.py --version 0.1.0
```

Output goes to `desktop-release/`. Linux `.rpm` needs `rpmbuild` (`apt install
rpm`). A local build is always unsigned; its `installation.json` records
`signing.applied = false`, and its filename is the same as a signed build's
(`Raiker-<version>-<target>[-setup].<ext>`). To smoke-test a
build or an installation: `python -m raiker.app.desktop_smoke --host <path to
resources/host/Raiker>`.

## Publishing a release

1. Merge to `main` and wait for its checks to pass.
2. Run **Actions → Release → Run workflow** on `main`. Choose what kind of release
   it is and write what changed.
3. Review the draft it creates, then publish it. Publishing makes the version tag.

The workflow works out the version, refuses a commit whose required checks did
not pass, and builds, installs, tests and uninstalls every target. It then
creates a **draft** with one installer per platform:

| Platform | Release asset |
|---|---|
| Windows x86-64 | `Raiker-<version>-windows-x86_64-setup.exe` |
| Windows on Arm | `Raiker-<version>-windows-arm64-setup.exe`: the x86-64 setup program, tested on a Windows on Arm runner; it runs under Windows' built-in emulation |
| macOS (Apple silicon) | `Raiker-<version>-macos-arm64.dmg` |
| Linux x86-64 | `Raiker-<version>-linux-x86_64.AppImage` |
| Linux ARM64 | `Raiker-<version>-linux-arm64.AppImage` |

### Version numbers

Nobody types a version. `scripts/next_version.py` reads the published releases
and tags:

| Choice | When | Example |
|---|---|---|
| *(first release)* | Nothing is released yet | `0.1.0` |
| `update` | Every ordinary release, fixes included | `0.1.0` → `0.1.1` → `0.1.2` |
| `major-change` | A major change | `0.1.x` → `0.2.0`; after `1.0.0`, `1.x.y` → `2.0.0` |

A waiting draft stops the next run, because it would get the same number. Publish
or delete it first. Never push a `vX.Y.Z` tag by hand: the next release counts
from the highest one. Raiker only offers a strictly newer version, so a stray
`v0.9.0` would hide every later `0.1.x`.

### What an owner sees

No Apple, Windows or Linux certificate is needed, and the workflow reads none.

- macOS and Windows ask them to confirm the first start. The release notes say how.
- Raiker does not update such a build by itself. Once a day it reads this
  repository's releases, says when a newer one is out, and **Update** downloads the
  installer. It passes over drafts. What you type as the release's notes is shown
  under **What's new**.
- Each download can still be checked: it is signed with this repository's GitHub
  identity (`gh attestation verify`) and listed in `SHA256SUMS.txt`.

A Mac build without a certificate is signed ad hoc, which needs no account.
Without that, macOS calls a downloaded app damaged and offers no way to open it,
so the build refuses an app whose signature does not match its contents.

`desktop-package.yml` can still sign with platform certificates when a workflow
passes it `signed: true` and the identities. The release workflow does not.

The version tag is made at the commit the run built, never at whatever the branch
points to by then. A run stops before drafting when the tag already names another
commit, and each download's provenance must name the same commit
(`scripts/check_release_tag.sh`).

### After the first release is published

The README and [Getting started](getting-started.md) say that no installer has been
published yet and send people to the source install. Once the release is public (a draft
is not), remove that sentence from both and put the download first in the README. Do the
opposite if a release is withdrawn and none is left. `tests/test_install_docs.py` fails
when only one of the two is changed, or when a page links to one fixed release.

## Fixing a bad release

The updater never installs a version that is not strictly newer, so replace a bad
release with a fixed `update`, not with an older one. An owner can return to the
previous build locally: macOS and AppImage keep a `.previous` copy, and Windows
reinstalls the earlier installer. An older build refuses to open data a newer one
migrated, so going back past a migration needs the backup taken before the update.

## User release checklist

Every release delivered to users follows the
[user release criteria](../plans/USER_RELEASE_PLAN.md#user-release-criteria)
and [test acceptance checklist](../plans/TESTING.md#user-release-acceptance).
The run summary names the version and commit; the draft lists each download's
SHA-256.

In the release notes, list qualified platforms and capabilities, installer
signing and checksum verification, the supported install or update path,
backup and rollback instructions, known issues and the feedback route.
Include the documented HTTPS and two-step sign-in requirements when remote
access is offered. Review the draft and verify its assets before publishing.

## Compatibility and migration policy

- Application files and owner data are separate: nothing in the profile folder
  is written by an installer or an update.
- The database carries a schema generation. A release may migrate it forward
  when it first opens; it must never require a migration to run before the
  owner can export or back up their data.
- A build refuses to open a database whose generation is newer than its own
  (`store_schema_newer`), so a downgrade cannot corrupt data. Settings →
  Updates says which recovery point can open the current data.
- An update never enables a capability, changes a permission's decision mode,
  or grants anything. New capabilities ship off or ask first, as the
  [permissions model](permissions-and-runtime-modes.md) requires.
- The update index and manifest schemas are versioned (`schema: 1`). A new field
  is only added together with a reader that accepts it, published in an earlier
  release than any index that uses it.
- Desktop and payload installations read separate indexes (`desktop-<channel>.json`
  and `<channel>.json`), so neither can be offered the other's artifact.
