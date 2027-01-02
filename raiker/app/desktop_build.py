# SPDX-License-Identifier: Apache-2.0
"""Build the desktop application an owner installs.

Two layers, run in order by :func:`build_app` (``scripts/build_desktop_app.py``):

1. **The frozen host** — PyInstaller turns the service, its package data, the
   governed-command runner and the built web app into one directory with its
   own interpreter (``desktop-dist/Raiker/``). Nothing on the owner's machine
   needs Python.
2. **The desktop package** — the pinned electron-builder wraps the Electron
   window around that directory (``desktop/electron-builder.yml``) and produces
   this platform's installers.

Between them the build writes the provenance record the running product reads
(:func:`raiker.app.desktop_release.desktop_record`) and runs the frozen host
through :mod:`raiker.app.desktop_smoke`, so a host that cannot start is never
packaged. After them it writes a schema-1 manifest per installer and
``SHA256SUMS``.

``python scripts/build_desktop.py`` still builds only the frozen host.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from importlib import metadata
from pathlib import Path

#: electron-builder is fetched by exact version, never a range: the package an
#: owner installs must not change because a builder release did.
ELECTRON_BUILDER = "electron-builder@26.17.0"


def pyinstaller_command(
    *, source_root: Path, web_assets: Path, out_dir: Path, platform_name: str = sys.platform,
    bundle_voice: bool = False,
) -> list[str]:
    separator = ";" if platform_name == "win32" else ":"
    entry = source_root / "raiker" / "app" / "launcher.py"
    return [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onedir",
        *(
            ["--windowed", "--icon", str(source_root / "raiker" / "assets" / "raiker-icon.ico")]
            if platform_name == "win32" else []
        ),
        "--name",
        "Raiker",
        "--paths",
        str(source_root),
        "--distpath",
        str(out_dir),
        "--workpath",
        str(out_dir / ".work"),
        "--specpath",
        str(out_dir / ".spec"),
        *(
            [arg for module in ("kokoro_onnx", "onnxruntime", "phonemizer", "espeakng_loader", "pywhispercpp")
             for arg in ("--collect-all", module)]
            + [arg for name, _ in voice_runtime_pins(source_root)
               for arg in ("--copy-metadata", name)]
            + ["--add-data", f"{source_root / 'docs' / 'licensing' / 'voice'}{separator}docs/licensing/voice"]
            if bundle_voice else [arg for module in ("kokoro_onnx", "onnxruntime", "phonemizer", "espeakng_loader", "pywhispercpp")
                                   for arg in ("--exclude-module", module)]
        ),
        "--collect-all",
        "pystray",
        "--collect-all",
        "PIL",
        # Raiker's own package data — model profiles, the icon, the built-in
        # skills, the governed-command runner under `raiker/native/` — is read
        # from beside the modules at start. PyInstaller follows imports, not data
        # files, so without this the frozen host stopped on its first read of
        # `raiker/config/model-profiles.json` and never served.
        "--collect-data",
        "raiker",
        # Executors, providers and routes are resolved by name at run time.
        "--collect-submodules",
        "raiker",
        # Keyring finds its Keychain and Secret Service backends
        # through package entry points, which live in its distribution metadata.
        *(
            []
            if platform_name == "win32"
            else ["--collect-submodules", "keyring", "--copy-metadata", "keyring"]
        ),
        # Nothing in Raiker uses pkg_resources, and PyInstaller's runtime hook
        # for it fails against current setuptools on macOS before the host can
        # start (`pkg_resources has no attribute NullProvider`).
        "--exclude-module",
        "pkg_resources",
        "--add-data",
        f"{web_assets}{separator}web",
        # The in-app Guide reads the guide folder beside the package
        # (`raiker.guide.guide_root`); a frozen host carries it there too.
        "--add-data",
        f"{source_root / 'docs' / 'guide'}{separator}docs/guide",
        str(entry),
    ]


def voice_runtime_pins(source_root: Path) -> list[tuple[str, str]]:
    """The opt-in runtime uses the exact separately hash-locked dependencies."""
    pins = []
    for line in (source_root / "requirements" / "voice.txt").read_text().splitlines():
        if line and not line.startswith(("#", " ")):
            name, version = line.split(" ", 1)[0].split("==", 1)
            pins.append((name, version))
    return pins


def restore_native_runner(*, source_root: Path, host_dir: Path) -> None:
    """Put the command runner back as it was built.

    PyInstaller signs every macOS program it collects, which changes the runner
    after its fingerprint was recorded, and Raiker then refuses to use it.
    """
    for built in sorted((source_root / "raiker" / "native").glob("*/digest.json")):
        frozen = host_dir / "_internal" / "raiker" / "native" / built.parent.name
        if frozen.is_dir():
            shutil.rmtree(frozen)
            shutil.copytree(built.parent, frozen)


def freeze_host(*, source_root: Path, web_assets: Path, out_dir: Path, bundle_voice: bool = False) -> int:
    if not (source_root / "raiker" / "app" / "launcher.py").is_file():
        raise SystemExit("source root does not contain raiker/app/launcher.py")
    if not (web_assets / "index.html").is_file():
        raise SystemExit("web assets do not contain index.html")
    if bundle_voice:
        for name, expected in voice_runtime_pins(source_root):
            try:
                installed = metadata.version(name)
            except metadata.PackageNotFoundError:
                raise SystemExit(f"voice runtime missing: {name}; install requirements/voice.txt with --require-hashes") from None
            if installed != expected:
                raise SystemExit(f"voice runtime mismatch: {name} needs {expected}, found {installed}")
    out_dir.mkdir(parents=True, exist_ok=True)
    completed = subprocess.run(  # noqa: S603 - argv is fixed and paths are explicit
        pyinstaller_command(source_root=source_root, web_assets=web_assets, out_dir=out_dir, bundle_voice=bundle_voice),
        check=False,
    )
    if completed.returncode == 0:
        restore_native_runner(source_root=source_root, host_dir=out_dir / "Raiker")
    return completed.returncode


def main(argv: list[str] | None = None) -> int:
    """Freeze only the host (``scripts/build_desktop.py``)."""
    parser = argparse.ArgumentParser(description="Build Raiker's host as a self-contained directory.")
    parser.add_argument("--source-root", default=".")
    parser.add_argument("--web-assets", default="web/dist")
    parser.add_argument("--out", default="desktop-dist")
    parser.add_argument("--bundle-voice", action="store_true", help="Include the hash-locked personal Kokoro runtime.")
    args = parser.parse_args(argv)
    return freeze_host(
        source_root=Path(args.source_root).resolve(),
        web_assets=Path(args.web_assets).resolve(),
        out_dir=Path(args.out).resolve(),
        bundle_voice=args.bundle_voice,
    )


def host_executable(host_dir: Path, platform_name: str = sys.platform) -> Path:
    return host_dir / ("Raiker.exe" if platform_name == "win32" else "Raiker")


def builder_command(
    *, target_id: str, version: str, signed: bool = False, npx: str = "npx"
) -> list[str]:
    """electron-builder's argv.

    A Mac app without an Apple certificate is signed ad hoc (identity ``-``),
    which needs no account. Left unsigned, the seal Electron ships with no
    longer matches, and macOS calls a downloaded copy damaged, with no way to
    open it.
    """
    from raiker.app.desktop_release import desktop_target

    target = desktop_target(target_id)
    return [
        npx,
        "--yes",
        ELECTRON_BUILDER,
        "--config",
        "electron-builder.yml",
        *target.builder_args,
        "--publish",
        "never",
        f"-c.extraMetadata.version={version}",
        *(["-c.mac.identity=-"] if target_id.startswith("macos-") and not signed else []),
    ]


def builder_environment(*, target_id: str, signed: bool, environ: dict[str, str]) -> dict[str, str]:
    """The environment electron-builder runs in.

    Names follow from the target alone. An unsigned build turns off identity
    discovery outright, so a developer machine with a certificate in its
    keychain cannot produce a build whose record says unsigned that is in fact
    signed — or the reverse.
    """
    env = dict(environ)
    env["RAIKER_TARGET"] = target_id
    if not signed:
        env["CSC_IDENTITY_AUTO_DISCOVERY"] = "false"
        if target_id.startswith("macos-"):
            # PR builds also need the explicit ad hoc (-) seal after replacing Electron resources.
            env["CSC_FOR_PULL_REQUEST"] = "true"
        for name in ("CSC_NAME", "CSC_LINK", "CSC_KEY_PASSWORD", "WIN_CSC_LINK", "WIN_CSC_KEY_PASSWORD",
                     "APPLE_API_KEY", "APPLE_API_KEY_ID", "APPLE_API_ISSUER"):
            env.pop(name, None)
    return env


def packaged_apps(release: Path) -> list[Path]:
    """The unpacked application electron-builder made the installers from."""
    apps = sorted(release.glob("mac*/*.app"))
    return apps or [release / "mac-arm64" / "Raiker.app"]


def seal_problem(app: Path) -> str:
    """Why macOS would call this app damaged, or nothing."""
    checked = subprocess.run(  # noqa: S603 - fixed argv
        ["/usr/bin/codesign", "--verify", "--deep", "--strict", str(app)],
        capture_output=True, text=True, check=False,
    )
    if checked.returncode == 0:
        return ""
    return checked.stderr.strip() or f"codesign exited {checked.returncode}"


# Native directories use platform.machine(), whereas installer names use
# release target IDs. Windows also ships a Linux runner for WSL2.
_RUNNER_TAGS = {
    "macos-arm64": ("macos-arm64",),
    "linux-x86_64": ("linux-x86_64",),
    "linux-arm64": ("linux-aarch64",),
    "windows-x86_64": ("windows-amd64", "wsl-x86_64"),
}


def runner_problems(release: Path, target_id: str) -> list[str]:
    """Verify each packaged host, even when the whole native directory is absent."""
    hosts = sorted(release.glob("**/host/_internal"))
    if not hosts:
        return [f"packaged host missing: {release}"]
    problems = []
    for host in hosts:
        native = host / "raiker" / "native"
        expected = {native / tag / "digest.json" for tag in _RUNNER_TAGS[target_id]}
        for manifest in sorted(expected.union(native.glob("*/digest.json"))):
            tag = manifest.parent.name
            name = "raiker-command-runner.exe" if tag.startswith("windows-") else "raiker-command-runner"
            binary = manifest.parent / name
            if not manifest.is_file():
                problems.append(f"command runner manifest missing: {manifest}")
                continue
            try:
                recorded = json.loads(manifest.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                recorded = None
            if (not isinstance(recorded, dict) or recorded.get("platform") != tag
                    or recorded.get("binary") != name):
                problems.append(f"invalid command runner manifest: {manifest}")
            elif not binary.is_file():
                problems.append(f"command runner missing: {binary}")
            elif hashlib.sha256(binary.read_bytes()).hexdigest() != recorded.get("sha256"):
                problems.append(f"command runner changed after its fingerprint was recorded: {binary}")
    return problems


def build_app(argv: list[str] | None = None) -> int:
    from raiker.app.desktop_release import (
        DESKTOP_TARGETS,
        artifact_names,
        current_desktop_target,
        desktop_record,
        write_checksums,
        write_manifests,
        write_record,
    )
    from raiker.app.release import _key_from_env, public_key_of

    here = current_desktop_target()
    parser = argparse.ArgumentParser(
        description="Build Raiker's desktop installers for this machine's platform."
    )
    parser.add_argument("--version", default="0.0.0")
    parser.add_argument("--target", default=None, help="Defaults to this machine's target.")
    parser.add_argument("--channel", default="stable")
    parser.add_argument("--commit", default=None)
    parser.add_argument("--signed", action="store_true",
                        help="Platform signing identities are configured. Set only by the release workflow.")
    parser.add_argument("--source-root", default=".")
    parser.add_argument("--web-assets", default="web/dist")
    parser.add_argument("--out", default="desktop-release", help="Where the installers are collected.")
    parser.add_argument(
        "--channel-url", default="",
        help="HTTPS URL of the signed desktop-<channel>.json this build checks by default.",
    )
    parser.add_argument(
        "--self-signed", action="store_true",
        help="The platform certificate is Raiker's own, not one the OS trusts (IN-3). Recorded for Settings.",
    )
    parser.add_argument("--bundle-voice", action="store_true", help="Include the hash-locked personal Kokoro runtime.")
    parser.add_argument("--skip-freeze", action="store_true", help="Reuse desktop-dist/Raiker.")
    parser.add_argument("--skip-smoke", action="store_true", help="Do not start the frozen host.")
    args = parser.parse_args(argv)
    if args.bundle_voice and args.skip_freeze:
        parser.error("--bundle-voice requires a fresh freeze; remove --skip-freeze")

    target_id = args.target or (here.target_id if here else "")
    known = {target.target_id for target in DESKTOP_TARGETS}
    if target_id not in known:
        parser.error(f"unknown or unsupported target {target_id!r}; choose one of {sorted(known)}")
    source_root = Path(args.source_root).resolve()
    host_root = source_root / "desktop-dist"
    host_dir = host_root / "Raiker"

    if not args.skip_freeze:
        shutil.rmtree(host_dir, ignore_errors=True)
        code = freeze_host(
            source_root=source_root, web_assets=Path(args.web_assets).resolve(), out_dir=host_root,
            bundle_voice=args.bundle_voice,
        )
        if code != 0:
            return code
    release_key = _key_from_env("RAIKER_RELEASE_SIGNING_KEY")
    update_channel = (
        {"url": args.channel_url, "public_key": public_key_of(release_key).hex(), "channel": args.channel}
        if args.channel_url and release_key is not None and args.signed
        else None
    )
    write_record(
        host_dir,
        desktop_record(
            version=args.version,
            target_id=target_id,
            channel=args.channel,
            signed=bool(args.signed),
            commit=args.commit,
            update_channel=update_channel,
            self_signed=bool(args.self_signed),
        ),
    )
    if not args.skip_smoke:
        from raiker.app.desktop_smoke import SmokeFailure, run

        try:
            for line in run(host_executable(host_dir), expect_signed=bool(args.signed)):
                print(f"[smoke] {line}", flush=True)
        except SmokeFailure as failure:
            print(f"[smoke] FAIL {failure}", file=sys.stderr)
            return 1

    desktop = source_root / "desktop"
    shutil.rmtree(desktop / "release", ignore_errors=True)
    # The shell's own TypeScript, compiled from this checkout: packaging never
    # reuses a `dist/` left over from another build.
    npm = shutil.which("npm") or "npm"
    built = subprocess.run([npm, "run", "build"], cwd=desktop, check=False)  # noqa: S603 - fixed argv
    if built.returncode != 0:
        return built.returncode
    npx = shutil.which("npx") or "npx"
    completed = subprocess.run(  # noqa: S603 - pinned tool, fixed argv
        builder_command(target_id=target_id, version=args.version, signed=bool(args.signed), npx=npx),
        cwd=desktop,
        env=builder_environment(target_id=target_id, signed=bool(args.signed), environ=dict(os.environ)),
        check=False,
    )
    if completed.returncode != 0:
        return completed.returncode
    changed = runner_problems(desktop / "release", target_id)
    for line in changed:
        print(f"refused: {line}", file=sys.stderr)
    if changed:
        return 1
    print("[package] the command runner matches its fingerprint", flush=True)
    if target_id.startswith("macos-"):
        from raiker.app.macos_minimum import MACOS_MINIMUM, check_app, named

        apps = packaged_apps(desktop / "release")
        problems = [line for app in apps for line in check_app(app)]
        problems += [problem for app in apps if (problem := seal_problem(app))]
        for line in problems:
            print(f"refused: {line}", file=sys.stderr)
        if problems:
            return 1
        print(f"[macos] nothing in the app needs more than macOS {named(MACOS_MINIMUM)}", flush=True)
        print("[macos] the app's signature matches its contents", flush=True)

    out_dir = Path(args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    names = list(artifact_names(args.version, target_id).values())
    for name in names:
        produced = desktop / "release" / name
        if not produced.is_file():
            print(f"refused: electron-builder did not produce {name}", file=sys.stderr)
            return 1
        shutil.copy2(produced, out_dir / name)
    artifacts = write_manifests(
        out_dir,
        version=args.version,
        target_id=target_id,
        signed=bool(args.signed),
        channel=args.channel,
        private_key=release_key,
    )
    published = names + [a.manifest_path.name for a in artifacts] + [
        a.signature_path.name for a in artifacts if a.signature_path is not None
    ]
    checksums = write_checksums(out_dir, names, name=f"SHA256SUMS-{target_id}.txt")
    (out_dir / f"desktop-{target_id}.json").write_text(
        json.dumps(
            {
                "version": args.version,
                "target": target_id,
                "signed": bool(args.signed),
                "commit": args.commit,
                "artifacts": [
                    {"name": a.path.name, "sha256": a.sha256, "size": a.path.stat().st_size}
                    for a in artifacts
                ],
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    print(json.dumps({"target": target_id, "published": published, "checksums": checksums.name}, indent=2))
    return 0
