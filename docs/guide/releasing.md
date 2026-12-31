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
`windows-11-arm` runner. Beside the installers each release carries a schema-1
manifest and signature per file (`<file>.manifest.json`, `.sig`),
`desktop-<channel>.json` and its `.sig` (the signed update index),
`release-public-key.txt`, the SPDX SBOM `raiker-<v>.spdx.json`, the signed
`release-provenance.json`, and `SHA256SUMS`.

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

No Apple, Windows or Linux certificate is needed. Run **Actions → Release → Run
workflow** with the version (`X.Y.Z`), the channel (`stable` or `beta`) and
`publish: true`, and leave `signing` on `skip`. The workflow builds, installs and
tests every target and creates a **draft** with one installer per platform.
Review the draft, then publish it.

What an owner sees without certificates:

- macOS and Windows ask them to confirm the first start. The release notes say how.
- Raiker does not update such a build by itself. Once a day it reads this
  repository's releases, says when a newer one is out, and **Update** downloads the
  installer. It passes over drafts, and over prereleases unless the build came from
  the `beta` channel, so publish a beta as a prerelease (the workflow marks it).
  What you type as the release's notes is shown under **What's new**.
- Each download can still be checked: it is signed with this repository's GitHub
  identity (`gh attestation verify`) and listed in `SHA256SUMS.txt`.

A Mac build without a certificate is signed ad hoc, which needs no account.
Without that, macOS calls a downloaded app damaged and offers no way to open it,
so the build refuses an app whose signature does not match its contents.

### With platform certificates (optional)

Signing removes those questions and turns on updates from inside Raiker.

1. Configure the repository secrets once:

   | Secret | For |
   |---|---|
   | `APPLE_DEVELOPER_ID_CERTIFICATE`, `APPLE_DEVELOPER_ID_CERTIFICATE_PASSWORD` | Developer ID Application certificate (base64 `.p12`) |
   | `APPLE_NOTARY_KEY_ID`, `APPLE_NOTARY_ISSUER_ID`, `APPLE_NOTARY_PRIVATE_KEY` | App Store Connect API key for notarisation (base64 `.p8`) |
   | `WINDOWS_AUTHENTICODE_CERTIFICATE`, `WINDOWS_AUTHENTICODE_PASSWORD` | Authenticode certificate (base64 `.pfx`) |
   | `LINUX_PACKAGE_SIGNING_KEY`, `LINUX_PACKAGE_SIGNING_KEY_PASSWORD` | GPG key for detached package signatures |
   | `RAIKER_RELEASE_SIGNING_KEY` | Raw Ed25519 private key (hex) for manifests, the update index and provenance |

   Optionally set the repository variable `RAIKER_DESKTOP_CHANNEL_URL` to the
   HTTPS URL where `desktop-stable.json` will be served. Signed builds then
   carry it, so owners can check for updates from Settings without pinning a
   channel. The host must serve files directly: redirects are refused, so a
   GitHub Releases download URL does not work. GitHub Pages or any static host
   does.

   The public halves are pinned in `desktop/signing/identities.json` (Windows
   thumbprint, Linux key and fingerprint, release public key). Every signed
   installer, and the installed program, is checked against those pins by
   `python -m raiker.app.platform_signatures`. When you rotate a secret,
   update its pin in the same change, or the release refuses. The Windows
   pin's `self_signed: true` lets Windows' *untrusted root* status pass and
   records the build as self-signed; set it to `false` with a CA certificate.

2. Run **Actions → Release → Run workflow** with the version (`X.Y.Z`), channel
   (`stable` or `beta`), `signing: require`, and `publish: true`. Without an
   Apple Developer ID, use `signing: require-except-macos`: Windows and Linux
   are signed, macOS is built unsigned, and the notes say so.
3. The workflow builds and tests every target with its identity, refuses a
   target whose identity is missing, builds and signs `desktop-<channel>.json`,
   the SBOM and the provenance, verifies all of it the way an installed Raiker
   will, and creates a **draft** release.
4. Review the draft, then publish it. The draft carries exactly **one
   installer per platform**, named for the platform, with their SHA-256 in the
   notes:

   | Platform | Release asset |
   |---|---|
   | Windows x86-64 | `Raiker-<version>-windows-x86_64-setup.exe` |
   | Windows on Arm | `Raiker-<version>-windows-arm64-setup.exe` — the x86-64 setup program, installed, smoke-tested and uninstalled on a Windows on Arm runner; it runs under Windows' built-in emulation |
   | macOS (Apple silicon) | `Raiker-<version>-macos-arm64.dmg` |
   | Linux x86-64 | `Raiker-<version>-linux-x86_64.AppImage` |
   | Linux ARM64 | `Raiker-<version>-linux-arm64.AppImage` |

   The other formats (`.msi`, macOS `.zip`, `.deb`, `.rpm`) are still built,
   installed and tested on every run and stay in the workflow artifacts
   (`scripts/select_release_assets.py` chooses the five). Copy the run's
   `release-channel` artifact — `desktop-<channel>.json` and its `.sig`, every
   installer the updater replaces an installation with, and their manifests and
   signatures — to the channel host.

The version tag is made at the commit the run built, never at whatever the branch points to
by then. A run stops before building, and again before publishing, when the tag already
names another commit, and each download's provenance must name the same commit
(`scripts/check_release_tag.sh`).

### After the first release is published

The README and [Getting started](getting-started.md) say that no installer has been
published yet and send people to the source install. Once the release is public (a draft
is not), remove that sentence from both and put the download first in the README. Do the
opposite if a release is withdrawn and none is left. `tests/test_install_docs.py` fails
when only one of the two is changed, or when a page links to one fixed release.

## Prerelease, stable, rollback and patches

- **Prerelease:** release to the `beta` channel. Only installations pinned to
  `desktop-beta.json` are offered it.
- **Stable:** release the same commit again to `stable` with a new version, or
  promote by publishing a stable release of the version that soaked on beta.
- **Rollback:** the updater never installs a version that is not strictly
  newer, so a bad release is withdrawn by publishing a fixed **patch** version
  (`X.Y.Z+1`), not by re-pointing the channel at an older one. An owner can
  return to the previous build locally: macOS and AppImage keep a `.previous`
  copy, and Windows reinstalls the earlier installer. An older build refuses to
  open data a newer one migrated, which is why rollback of a migrating release
  needs the backup taken before the update.
- **Patch:** branch from the release tag, fix, and release `X.Y.Z+1` to the
  same channel.

## The first release: 0.1.0

Numbering starts at `0.1.0`. Never push a tag or publish a release above
`0.1.0` before it: the updater only offers a strictly newer version, so a stray
`0.9.0` would hide every later `0.x` release. (A local-only `v0.9.0` tag from an
earlier draft was never pushed; remove it with `git tag -d v0.9.0`.) Then run **Actions → Release** with version `0.1.0`
and channel `beta`, soak it, and promote it to `stable` as `0.1.1` or later.

## User release checklist

Every release delivered to users follows the
[user release criteria](../plans/USER_RELEASE_PLAN.md#user-release-criteria)
and [test acceptance checklist](../plans/TESTING.md#user-release-acceptance).
Use a final `X.Y.Z` version and record the candidate commit and artifact
digests in the draft evidence.

The workflow's `stable` and `beta` inputs select the technical distribution
path. Neither needs platform certificates, and both follow the same user
release readiness policy. Installations configured for the historical beta
feed need a verified update or manual migration path before moving to stable.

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
