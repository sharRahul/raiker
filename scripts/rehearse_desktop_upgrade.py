# SPDX-License-Identifier: Apache-2.0
"""Rehearse a published-to-candidate desktop upgrade on a disposable CI runner."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from raiker.app.desktop_smoke import _free_port, _quit, _request, _start

PACKAGES = {
    "linux-arm64": "*.deb",
    "linux-x86_64": "*.deb",
    "macos-arm64": "*.dmg",
    "windows-x86_64": "*-setup*.exe",
}


def installer(directory: Path, pattern: str, checksum_name: str) -> tuple[Path, str]:
    matches = sorted(directory.glob(pattern))
    if len(matches) != 1:
        raise ValueError(f"Expected one {pattern} in {directory}, found {len(matches)}")
    package = matches[0]
    entries = []
    for line in (directory / checksum_name).read_text(encoding="utf-8-sig").splitlines():
        match = re.fullmatch(r"([a-fA-F0-9]{64}) [ *](.+)", line)
        if match and match[2] in {package.name, f"./{package.name}"}:
            entries.append(match[1].lower())
    with package.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if entries != [digest]:
        raise ValueError(f"Missing, ambiguous or incorrect checksum for {package.name}")
    return package.resolve(), digest


def install(package: Path, target: str, scratch: Path) -> Path:
    if target.startswith("linux-"):
        subprocess.run(["sudo", "apt-get", "install", "-y", str(package)], check=True)
        return Path("/opt/Raiker/resources/host/Raiker")
    if target.startswith("windows-"):
        subprocess.run([str(package), "/S"], check=True, timeout=180)
        return Path(os.environ["LOCALAPPDATA"]) / "Programs/Raiker/resources/host/Raiker.exe"

    mount = scratch / "mount"
    app = Path.home() / "Applications/Raiker.app"
    subprocess.run(
        ["hdiutil", "attach", str(package), "-nobrowse", "-readonly", "-mountpoint", str(mount)],
        check=True,
    )
    try:
        app.parent.mkdir(exist_ok=True)
        if app.exists():
            shutil.rmtree(app)
        subprocess.run(["ditto", str(mount / "Raiker.app"), str(app)], check=True)
    finally:
        subprocess.run(["hdiutil", "detach", str(mount)], check=True)
    return app / "Contents/Resources/host/Raiker"


def check_profile(host: Path, scratch: Path, password: str, *, seed: bool) -> None:
    workspace = scratch / "workspace"
    port = _free_port()
    process, url = _start(host, workspace, port, scratch / "host.log")
    try:
        status, result = _request(f"{url}api/health")
        if status != 200 or not isinstance(result, dict) or result.get("store") != "ok":
            raise RuntimeError("Installed host could not open the workspace")
        action = "register" if seed else "login"
        status, result = _request(
            f"{url}api/auth/{action}", method="POST",
            body={"username": "upgrade-owner", "password": password},
        )
        if status != 200 or not isinstance(result, dict) or not result.get("token"):
            raise RuntimeError(f"Workspace owner {action} failed with status {status}")
        token = result["token"]
        if seed:
            status, setup = _request(
                f"{url}api/setup", method="PUT", token=token,
                body={"status": "in_progress", "stage": "model"},
            )
        else:
            status, setup = _request(f"{url}api/setup", token=token)
        if status != 200 or not isinstance(setup, dict) or setup.get("stage") != "model":
            raise RuntimeError("Setup progress did not survive")
    finally:
        _quit(host, workspace, port, process)


def provenance(host: Path, version: str, target: str) -> dict[str, Any]:
    record = json.loads((host.parent / "installation.json").read_text(encoding="utf-8"))
    if (
        record.get("version") != version
        or record.get("distribution") != "desktop"
        or record.get("target") != target
    ):
        raise ValueError(f"Installed host does not identify itself as Raiker desktop {version} for {target}")
    return record


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", choices=PACKAGES, required=True)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--baseline-version", required=True)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--version", required=True)
    args = parser.parse_args()
    baseline_version = tuple(map(int, args.baseline_version.split(".")))
    candidate_version = tuple(map(int, args.version.split(".")))
    if candidate_version <= baseline_version:
        parser.error("The candidate version must be newer than the baseline")
    pattern = PACKAGES[args.target]
    baseline, baseline_digest = installer(args.baseline, pattern, "SHA256SUMS.txt")
    candidate, candidate_digest = installer(args.candidate, pattern, f"SHA256SUMS-{args.target}.txt")
    print(f"Baseline {baseline.name} SHA-256 {baseline_digest}", flush=True)
    print(f"Candidate {candidate.name} SHA-256 {candidate_digest}", flush=True)
    with tempfile.TemporaryDirectory(prefix="raiker-upgrade-") as temporary:
        scratch = Path(temporary)
        password = secrets.token_urlsafe(18) + "Aa1!"
        host = install(baseline, args.target, scratch)
        provenance(host, args.baseline_version, args.target)
        check_profile(host, scratch, password, seed=True)
        host = install(candidate, args.target, scratch)
        record = provenance(host, args.version, args.target)
        if record.get("commit") != os.environ["GITHUB_SHA"]:
            raise ValueError("Installed candidate provenance does not match the workflow commit")
        check_profile(host, scratch, password, seed=False)
        check_profile(host, scratch, password, seed=False)
    print(f"PASS {args.target} {args.baseline_version} -> {args.version}: owner and setup survive upgrade and restart")
    print(f"Candidate provenance: {json.dumps(record, sort_keys=True)}")


if __name__ == "__main__":
    main()
