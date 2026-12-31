from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml


def _workflow() -> dict[str, Any]:
    return yaml.load(
        Path(".github/workflows/ci.yml").read_text(encoding="utf-8"),
        Loader=yaml.BaseLoader,
    )


def _pinned_or_local(reference: str) -> bool:
    """A third-party action pinned to a full commit, or one of this repository's own."""
    if reference.startswith("./"):
        return True
    return "@" in reference and len(reference.split("@", 1)[1]) == 40


def test_every_action_reference_is_pinned_or_local() -> None:
    """Moving shared set-up into a local action must not unpin it.

    A local action is reviewed with the workflows that use it, so it may be
    referenced by path; what it uses in turn is held to the same rule.
    """
    files = sorted(Path(".github/workflows").glob("*.yml")) + sorted(
        Path(".github/actions").glob("*/action.yml")
    )
    unpinned: list[str] = []
    for path in files:
        document = yaml.load(path.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
        steps = [
            step
            for job in document.get("jobs", {}).values()
            for step in job.get("steps", [])
        ] + list(document.get("runs", {}).get("steps", []))
        unpinned += [
            f"{path}: {step['uses']}"
            for step in steps
            if "uses" in step and not _pinned_or_local(step["uses"])
        ]
    assert len(files) >= 3
    assert unpinned == []
    local = [path for path in files if path.name == "action.yml"]
    for path in local:
        assert "actions/setup-python@" in path.read_text(encoding="utf-8")


def test_ci_runs_the_suite_under_the_products_memory_security_default() -> None:
    job = _workflow()["jobs"]["python"]
    steps = {step["name"]: step for step in job["steps"]}
    assert "Verify SQLCipher memory-security probe" in steps
    assert "scripts/test_shard.py --check 3" in steps["Every test file is in exactly one shard"]["run"]

    # The suite runs in three shards, each serially, each inside the limit the
    # single job used to reach, and under the product's own memory-security
    # default: fresh workspaces come from a schema template, so it
    # no longer has to be switched off to finish.
    tests = _workflow()["jobs"]["python-tests"]
    assert tests["strategy"]["matrix"]["shard"] == ["1", "2", "3"]
    test_step = {step["name"]: step for step in tests["steps"]}["Run tests"]
    assert "RAIKER_SQLCIPHER_MEMORY_SECURITY" not in (test_step.get("env") or {})
    assert "-vv" in test_step["run"]
    assert "scripts/test_shard.py ${{ matrix.shard }} 3" in test_step["run"]
    assert tests["timeout-minutes"] == "45"


def test_every_test_file_lands_in_exactly_one_shard() -> None:
    from scripts.test_shard import shards, test_files

    dealt = [name for bucket in shards(3) for name in bucket]
    assert sorted(dealt) == test_files()
    assert all(bucket for bucket in shards(3))


def test_execution_jobs_provision_native_runner_before_testing() -> None:
    for job, test_step in (
        ("python-tests", "Run tests"),
        ("build-faults", "Kill the host mid-check and read the outcome"),
    ):
        steps = _workflow()["jobs"][job]["steps"]
        names = [step["name"] for step in steps]
        assert names.index("Install native sandbox prerequisites") < names.index(test_step)
        assert names.index("Build native runner") < names.index(test_step)
        runs = {step["name"]: step.get("run", "") for step in steps}
        assert "scripts/ci_install_sandbox_packages.sh" in runs["Install native sandbox prerequisites"]
        assert "scripts/build_native_runner.py" in runs["Build native runner"]


def test_every_sandbox_job_installs_its_packages_through_the_retrying_script() -> None:
    using = 0
    for job in _workflow()["jobs"].values():
        names = [str(step.get("run", "")) for step in job.get("steps", [])]
        for index, run in enumerate(names):
            assert "apt-get install -y bubblewrap" not in run
            if "ci_install_sandbox_packages.sh" in run:
                using += 1
                # The script comes from the checkout, so that has to be first.
                assert any("actions/checkout" in str(s.get("uses", "")) for s in job["steps"][:index])
    assert using == 4


@pytest.mark.skipif(sys.platform == "win32", reason="a bash script for Linux runners")
@pytest.mark.parametrize(("stalls", "code", "installs"), [(0, 0, 1), (2, 0, 1), (3, 1, 0)])
def test_a_stalled_download_is_retried_and_then_reported(
    tmp_path: Path, stalls: int, code: int, installs: int
) -> None:
    log = tmp_path / "log"
    # `sudo` stands in for every privileged command: a timed-out download ends 124.
    fake = tmp_path / "sudo"
    fake.write_text(
        f"""#!/usr/bin/env bash
echo "$*" >> "{log}"
if [[ "$*" == *"apt-get update"* ]]; then
  [[ $(grep -c "apt-get update" "{log}") -gt {stalls} ]] || exit 124
fi
""",
        encoding="utf-8",
    )
    fake.chmod(0o755)
    env = {**os.environ, "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}", "RAIKER_CI_RETRY_DELAY": "0"}
    done = subprocess.run(
        ["bash", "scripts/ci_install_sandbox_packages.sh"], env=env, capture_output=True, text=True, check=False
    )
    assert done.returncode == code, done.stderr
    calls = log.read_text(encoding="utf-8").splitlines()
    assert sum("--no-download" in call for call in calls) == installs
    assert sum("bwrap-userns-restrict" in call for call in calls) == installs


def test_the_pillow_advisory_exception_stays_narrow() -> None:
    """One advisory is excused, and only while nothing here uses ImageMath."""
    text = Path(".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert re.findall(r"--ignore-vuln[ =](\S+)", text) == ["CVE-2026-137940"] * 2
    users = [
        str(path)
        for root in ("raiker", "scripts")
        for path in Path(root).rglob("*.py")
        if "ImageMath" in path.read_text(encoding="utf-8")
    ]
    assert users == []


def test_a_dependency_with_a_known_vulnerability_fails_ci() -> None:
    """Both ecosystems are audited on every change that could ship."""
    job = _workflow()["jobs"]["supply-chain"]
    runs = "\n".join(step.get("run", "") for step in job["steps"])
    assert "pip_audit" in runs
    assert "cargo audit" in runs
    assert "pyproject.toml" in runs
    # Every action is pinned to a commit, like the rest of this workflow.
    for step in job["steps"]:
        if "uses" in step:
            assert _pinned_or_local(step["uses"]), step["uses"]

    web = yaml.load(
        Path(".github/workflows/ci.yml").read_text(encoding="utf-8"), Loader=yaml.BaseLoader
    )
    web_runs = [step.get("run", "") for job in web["jobs"].values() for step in job["steps"]]
    assert any(run.startswith("npm audit") for run in web_runs)


def test_the_required_gate_needs_every_other_job() -> None:
    workflow = yaml.load(
        Path(".github/workflows/ci.yml").read_text(encoding="utf-8"), Loader=yaml.BaseLoader
    )
    jobs = workflow["jobs"]
    gate = jobs["all-checks-pass"]
    assert gate["name"].startswith("All required checks pass")
    assert gate["if"] == "always()"
    assert set(gate["needs"]) == set(jobs) - {"all-checks-pass"}


def test_macos_runs_outside_the_merge_gate_with_its_own_complete_gate() -> None:
    def load(name: str) -> dict:
        return yaml.load(
            Path(f".github/workflows/{name}").read_text(encoding="utf-8"), Loader=yaml.BaseLoader
        )

    ci = Path(".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert "runs-on: macos" not in ci and "macos-15" not in ci
    macos = load("macos.yml")
    gate = macos["jobs"]["all-checks-pass"]
    assert gate["if"] == "always()"
    assert set(gate["needs"]) == set(macos["jobs"]) - {"all-checks-pass"}
    # One Apple silicon job: a run must not need several of a scarce runner.
    assert [job["runs-on"] for job in macos["jobs"].values()].count("xcode-27") == 1
    steps = " ".join(step.get("run", "") for step in macos["jobs"]["apple-silicon"]["steps"])
    for check in ("test_remote_access.py", "cargo clippy", "cargo test --all", "--test sandbox_proof",
                  "test_sandbox_proof_approval.py", "check_sandbox_proof.py --leg macos_account"):
        assert check in steps, f"the Apple silicon job no longer runs {check}"
    assert "main" in macos["on"]["push"]["branches"] and "schedule" in macos["on"]


def test_capacity_retry_reruns_only_jobs_that_never_got_a_runner() -> None:
    retry = Path(".github/workflows/ci-capacity-retry.yml").read_text(encoding="utf-8")
    assert "not acquired by Runner" in retry
    assert "run_attempt < 3" in retry
    assert '[ "$failed" -eq 0 ]' in retry


def test_the_live_inference_check_the_release_trusts_fails_on_a_skip() -> None:
    workflow = Path(".github/workflows/llama-cpp.yml").read_text(encoding="utf-8")
    assert "No unskipped live inference result" in workflow
    assert "--junitxml" in workflow
