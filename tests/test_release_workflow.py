# SPDX-License-Identifier: Apache-2.0
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

from raiker.app.release import TARGETS_BY_ID
from scripts import next_version, release_gate

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW_PATH = ROOT / ".github" / "workflows" / "release.yml"
#: DIST-11 — the per-target build, install and test of the desktop installers,
#: called by the release with the signing identities.
PACKAGE_PATH = ROOT / ".github" / "workflows" / "desktop-package.yml"


def _workflow(path: Path = WORKFLOW_PATH) -> dict[str, Any]:
    loaded = yaml.load(path.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
    assert isinstance(loaded, dict)
    return loaded


def _step(job: dict[str, Any], name: str) -> dict[str, Any]:
    for step in job["steps"]:
        if step.get("name") == name:
            return step
    raise AssertionError(f"missing workflow step: {name}")


def test_release_workflow_is_manual_and_creates_only_a_draft() -> None:
    workflow = _workflow()
    assert set(workflow["on"]) == {"workflow_dispatch"}
    assert set(workflow["jobs"]) == {"plan", "packages", "draft"}
    # The owner says what kind of change it is; the version follows from that.
    inputs = workflow["on"]["workflow_dispatch"]["inputs"]
    assert set(inputs) == {"change", "notes"}
    assert inputs["change"]["options"] == list(next_version.CHANGES)
    assert inputs["change"]["default"] == "update"
    assert workflow["concurrency"]["group"] == "release"

    job = workflow["jobs"]["draft"]
    assert "select_release_assets.py" in _step(job, "Choose one installer per platform")["run"]
    draft = _step(job, "Create the draft")["run"]
    assert "--draft" in draft and "${{" not in draft
    assert "assets/Raiker-*" in draft and "assets/SHA256SUMS.txt" in draft
    assert "does not update these downloads by itself" in draft
    assert "Privacy & Security → Open Anyway" in draft and "Run anyway" in draft
    # Installed copies read What's new from this heading (raiker/app/new_version.py).
    assert "## What changed" in draft


def test_no_signing_identity_can_stop_a_release() -> None:
    text = WORKFLOW_PATH.read_text(encoding="utf-8")
    assert "secrets." not in text and "secrets:" not in text
    assert "signed" not in _workflow()["jobs"]["packages"]["with"]


@pytest.mark.parametrize(
    ("released", "change", "expected"),
    [
        ([], "update", "0.1.0"),
        ([], "major-change", "0.1.0"),
        (["v0.1.0"], "update", "0.1.1"),
        (["v0.1.9", "v0.1.10", "v0.1.2"], "update", "0.1.11"),
        (["v0.1.7"], "major-change", "0.2.0"),
        (["v0.1.7", "v0.2.0"], "update", "0.2.1"),
        (["v1.4.2"], "major-change", "2.0.0"),
        (["v0.1.0", "v0.9.0-beta1", "vnext", "v01.2.3"], "update", "0.1.1"),
    ],
)
def test_each_release_gets_the_next_version(released: list[str], change: str, expected: str) -> None:
    assert next_version.next_version(released, change) == expected


def test_a_waiting_draft_is_refused_and_a_bare_tag_counts(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    releases: list[list[object]] = [["v0.1.0", False]]
    monkeypatch.setattr(
        next_version, "_github", lambda path, jq: releases if path.startswith("releases") else [["v0.1.1"]]
    )
    assert next_version.main(["--change", "update"]) == 0
    assert capsys.readouterr().out.strip() == "0.1.2"
    releases.append(["v0.1.2", True])
    with pytest.raises(SystemExit, match="a draft is waiting"):
        next_version.main(["--change", "update"])


def test_release_workflow_covers_supported_cross_platform_runners() -> None:
    assert {
        target_id: target.runner for target_id, target in TARGETS_BY_ID.items()
    } == {
        "macos-arm64": "macos-26",
        "windows-x86_64": "windows-2022",
        "linux-x86_64": "ubuntu-22.04",
        "linux-arm64": "ubuntu-22.04-arm",
    }


def test_the_release_builds_the_desktop_installers_at_the_planned_version() -> None:
    """DIST-01 — the release publishes the desktop package, not a venv installer."""
    packages = _workflow()["jobs"]["packages"]
    assert packages["uses"] == "./.github/workflows/desktop-package.yml"
    assert packages["with"] == {"version": "${{ needs.plan.outputs.version }}"}


def test_a_release_is_one_download_for_each_of_the_five_platforms() -> None:
    from raiker.app.desktop_release import release_asset_names

    assert [platform for _built, platform in release_asset_names("1.2.3").values()] == [
        "windows-x86_64", "windows-arm64", "macos-arm64", "linux-x86_64", "linux-arm64",
    ]


def test_desktop_packages_are_built_from_the_hash_locked_set() -> None:
    package = _workflow(PACKAGE_PATH)["jobs"]["package"]
    install = _step(package, "Install the hash-locked build environment")
    assert "--require-hashes --no-deps -r requirements/release-build.txt" in install["run"]
    assert "python -m pip install --no-deps -e ." in install["run"]


def test_a_required_signature_is_never_skipped_quietly() -> None:
    package = _workflow(PACKAGE_PATH)["jobs"]["package"]
    for name in ("Prepare the macOS signing identity", "Prepare the Authenticode identity",
                 "Prepare the Linux package signing key"):
        step = _step(package, name)
        assert "env.SIGNED == 'true'" in step["if"]
        assert "refused:" in step["run"]


def test_signing_is_decided_per_os_and_verified_against_the_pinned_identities() -> None:
    """IN-3 — Windows and Linux can be signed while macOS waits for Apple."""
    package = _workflow(PACKAGE_PATH)["jobs"]["package"]
    assert "!contains(inputs.unsigned_os || '', matrix.os)" in package["env"]["SIGNED"]
    for name, platform in (
        ("Verify the Linux signatures against the pinned key", "linux"),
        ("Verify the Authenticode signatures against the pinned publisher", "windows"),
    ):
        step = _step(package, name)
        assert "env.SIGNED == 'true'" in step["if"]
        assert f"raiker.app.platform_signatures {platform}" in step["run"]
    assert "release-key" in _step(package, "Check the release key is the one installed Raiker pins")["run"]
    arm = _workflow(PACKAGE_PATH)["jobs"]["windows-arm64-emulated"]
    assert "platform_signatures.py windows" in _step(arm, "Install, smoke-test and uninstall under emulation")["run"]


def test_every_target_is_installed_tested_and_uninstalled_on_its_runner() -> None:
    package = _workflow(PACKAGE_PATH)["jobs"]["package"]
    names = {step.get("name", "") for step in package["steps"]}
    for required in (
        "Install (Windows, NSIS per-user)",
        "Install (macOS, from the .dmg)",
        "Install (Linux, the .deb through apt)",
        "Smoke-test the installed host from a fresh profile",
        "Open the installed window, reach first run, and complete onboarding",
        "Uninstall (Windows) and check the data is kept",
        "Uninstall (macOS) and check the data is kept",
        "Uninstall (Linux) and check the data is kept",
    ):
        assert required in names, required


def test_release_artifact_actions_are_immutable() -> None:
    artifact_uses = [
        step["uses"]
        for path in (WORKFLOW_PATH, PACKAGE_PATH)
        for job in _workflow(path)["jobs"].values()
        for step in job.get("steps", [])
        if str(step.get("uses", "")).startswith(
            ("actions/upload-artifact@", "actions/download-artifact@")
        )
    ]

    assert len(artifact_uses) == 9
    assert all(
        re.fullmatch(r"actions/(?:upload|download)-artifact@[0-9a-f]{40}", use)
        for use in artifact_uses
    )


def test_every_linux_target_has_a_pinned_appimage_tool() -> None:
    """A target with no pin must fail the release, not fall back to `latest`."""
    from raiker.app.build_tools import pinned_tool

    linux = [target for target in TARGETS_BY_ID.values() if target.os_name == "linux"]
    assert linux
    for target in linux:
        tool = pinned_tool("appimagetool", target.arch)
        assert tool.version in tool.url, "the URL has to carry the version it claims"
        assert re.fullmatch(r"[0-9a-f]{64}", tool.sha256)
        assert "/continuous/" not in tool.url


def test_an_unpinned_architecture_is_refused_rather_than_guessed() -> None:
    import pytest

    from raiker.app.build_tools import pinned_tool

    with pytest.raises(ValueError, match="build_tool_not_pinned"):
        pinned_tool("appimagetool", "riscv64")


def _locked(path: Path) -> dict[str, list[str]]:
    """Each pinned requirement in an exported file and the digests it permits."""
    pins: dict[str, list[str]] = {}
    current: str | None = None
    for line in path.read_text(encoding="utf-8").splitlines():
        match = re.match(r"^([A-Za-z0-9_.-]+)==\S+", line)
        if match:
            current = match.group(1).lower().replace("_", "-")
            pins[current] = []
        elif current is not None and "--hash=sha256:" in line:
            pins[current].append(line.strip())
    return pins


def test_every_runtime_dependency_is_pinned_with_a_digest() -> None:
    import tomllib

    declared = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    locked = _locked(ROOT / "requirements" / "release.txt")
    for requirement in declared["project"]["dependencies"]:
        name = re.split(r"[<>=;!~\s\[]", requirement, maxsplit=1)[0].lower().replace("_", "-")
        assert name in locked, f"{name} is declared and not in requirements/release.txt"
    assert all(digests for digests in locked.values()), "a pin with no digest"


def test_the_build_set_carries_the_desktop_build_tool() -> None:
    locked = _locked(ROOT / "requirements" / "release-build.txt")
    assert "pyinstaller" in locked
    assert set(_locked(ROOT / "requirements" / "release.txt")) <= set(locked)


def test_a_release_requires_the_complete_beta_critical_suite() -> None:
    """Item 11 — no release of a commit whose beta evidence is incomplete."""
    plan = _workflow()["jobs"]["plan"]
    assert plan["permissions"]["checks"] == "read"
    assert plan["permissions"]["actions"] == "read"
    step = _step(plan, "Refuse a commit whose required checks did not pass")
    assert step["run"].strip() == "python3 scripts/release_gate.py"
    for workflow_file in ("ci.yml", "macos.yml"):
        jobs = _workflow(ROOT / ".github" / "workflows" / workflow_file)["jobs"]
        assert jobs["all-checks-pass"]["name"] in release_gate.AGGREGATE, (
            f"{workflow_file}'s gate is not required for a release"
        )
    assert release_gate.AGGREGATE < release_gate.REQUIRED
    assert {
        "Data safety drills",
        "Engine tests (ubuntu-24.04)",
        "Engine tests (xcode-27)",
        "Engine tests (windows-latest)",
        "Live install and inference (ubuntu-24.04)",
        "Live install and inference (xcode-27)",
        "Live install and inference (windows-latest)",
    } <= release_gate.REQUIRED


def test_every_published_download_is_signed_with_the_repository_identity() -> None:
    """Item 11 — keyless Sigstore signing, verified before the draft exists."""
    workflow = _workflow()
    for job in (workflow["jobs"]["draft"],):
        assert job["permissions"]["id-token"] == "write"
        assert job["permissions"]["attestations"] == "write"
        steps = [step.get("name", "") for step in job["steps"]]
        sign = _step(job, "Sign the downloads with the repository's GitHub identity")
        assert re.fullmatch(r"actions/attest-build-provenance@[0-9a-f]{40}", sign["uses"])
        assert sign["with"]["subject-path"] == "assets/Raiker-*"
        verify = _step(job, "Verify the signatures the way an owner will")["run"]
        assert "gh attestation verify" in verify and "--signer-workflow" in verify
        draft = next(step for step in steps if step.startswith("Create the"))
        assert steps.index(sign["name"]) < steps.index(draft)
        assert steps.index("Verify the signatures the way an owner will") < steps.index(draft)


def test_the_windows_package_carries_the_static_wsl_linux_runner() -> None:
    """Item 8 — Windows ships the Linux runner `--setup-wsl` installs into WSL2."""
    jobs = _workflow(PACKAGE_PATH)["jobs"]
    build = jobs["wsl-runner"]
    script = " ".join(step.get("run", "") for step in build["steps"])
    assert "x86_64-unknown-linux-musl" in script and "--wsl" in script
    assert "static" in script
    assert "wsl-runner" in jobs["package"]["needs"]
    steps = {step.get("name", ""): step for step in jobs["package"]["steps"]}
    bundle = steps["Bundle the WSL2 Linux runner into the Windows package"]
    assert bundle["if"] == "matrix.os == 'windows'"
    assert "--wsl --from" in bundle["run"]


def test_a_failed_mac_build_does_not_skip_the_windows_arm_test() -> None:
    job = _workflow(PACKAGE_PATH)["jobs"]["windows-arm64-emulated"]
    assert job["needs"] == "package"
    assert "!cancelled()" in job["if"], "the default condition needs every platform's build to pass"
    install = " ".join(step.get("run", "") for step in job["steps"])
    assert "no x86-64 setup.exe in the artifact" in install


def test_the_release_tag_is_made_at_the_commit_that_was_built() -> None:
    """Without --target, publishing a draft tags whatever main holds by then."""
    jobs = _workflow()["jobs"]
    for name in ("draft",):
        draft = _step(jobs[name], "Create the draft")["run"]
        assert '--target "$GITHUB_SHA"' in draft
        assert draft.index("check_release_tag.sh") < draft.index("gh release create")
        verify = _step(jobs[name], "Verify the signatures the way an owner will")["run"]
        assert '--source-digest "$GITHUB_SHA"' in verify


@pytest.mark.skipif(sys.platform == "win32", reason="the release jobs run on Linux")
def test_a_version_tag_on_another_commit_is_refused(tmp_path: Path) -> None:
    script = Path(__file__).resolve().parents[1] / "scripts" / "check_release_tag.sh"

    def git(*args: str) -> str:
        identity = ("-c", "user.name=t", "-c", "user.email=t@example.invalid")
        done = subprocess.run(
            ["git", *identity, *args], cwd=tmp_path, check=True, capture_output=True, text=True
        )
        return done.stdout.strip()

    def check(tag: str, commit: str, remote: str = ".") -> int:
        return subprocess.run(
            ["bash", str(script), tag, commit, remote], cwd=tmp_path, capture_output=True, check=False
        ).returncode

    git("init", "-q")
    git("commit", "-q", "--allow-empty", "-m", "a")
    first = git("rev-parse", "HEAD")
    git("tag", "v1.0.0")
    git("tag", "-a", "v1.1.0", "-m", "annotated")
    git("commit", "-q", "--allow-empty", "-m", "b")
    second = git("rev-parse", "HEAD")

    assert check("v2.0.0", second) == 0
    for tag in ("v1.0.0", "v1.1.0"):
        assert check(tag, first) == 0
        assert check(tag, second) != 0
    assert check("v2.0.0", "main") != 0
    # A remote that cannot be asked is not a tag that does not exist.
    assert check("v2.0.0", second, "./missing") != 0
