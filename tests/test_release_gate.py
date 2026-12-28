# SPDX-License-Identifier: Apache-2.0
"""The release gate sets aside only results GitHub never gave a runner."""

from __future__ import annotations

from typing import Any

import pytest

from scripts import release_gate as gate

MACOS = "macOS checks pass (v1)"
ENGINE = "Engine tests (macos-15)"
STARVED = "The job was not acquired by Runner of type hosted even after multiple attempts"


class FakeGitHub:
    """Each required check passed once (ids below 100) unless a test adds more."""

    def __init__(self) -> None:
        self.checks: list[list[Any]] = [
            [name, "github-actions", number, "success"]
            for number, name in enumerate(sorted(gate.REQUIRED), 1)
        ]
        self.jobs: dict[int, list[Any]] = {}
        self.attempts: dict[int, list[list[Any]]] = {}
        self.annotations: dict[int, str] = {}

    def aggregate(self, job_id: int, *others: tuple[int, str, str, str]) -> None:
        """A failed macOS gate; others are (id, conclusion, runner, annotation)."""
        self.checks.append([MACOS, "github-actions", job_id, "failure"])
        self.jobs[job_id] = [job_id, 1, "hosted"]
        self.attempts[job_id] = [[job_id, "failure", "hosted"]]
        for other, conclusion, runner, annotation in others:
            self.attempts[job_id].append([other, conclusion, runner])
            self.annotations[other] = annotation

    def __call__(self, path: str, jq: str) -> list[Any]:
        parts = path.split("?")[0].split("/")
        if parts[0] == "commits":
            return self.checks
        if parts[0] == "check-runs":
            return [[self.annotations.get(int(parts[1]), "")]]
        if parts[1] == "jobs":
            return [self.jobs[int(parts[2])]]
        return self.attempts[int(parts[2])]


@pytest.fixture
def api() -> FakeGitHub:
    return FakeGitHub()


def test_a_commit_that_passed_everything_may_be_released(api: FakeGitHub) -> None:
    assert gate.problems(api, "sha") == []


def test_a_nightly_without_a_runner_does_not_undo_an_earlier_pass(api: FakeGitHub) -> None:
    api.aggregate(200, (201, "cancelled", "", STARVED), (202, "success", "mac", ""))
    api.aggregate(300, (301, "cancelled", "", STARVED))
    assert gate.problems(api, "sha") == []


@pytest.mark.parametrize(
    "other",
    [
        (202, "failure", "mac", ""),
        (202, "timed_out", "mac", ""),
        (202, "cancelled", "mac", STARVED),  # it had a runner
        (202, "cancelled", "", "The run was canceled by the owner."),
        (202, "skipped", "", ""),
    ],
)
def test_any_other_result_beside_a_starved_job_still_blocks(
    api: FakeGitHub, other: tuple[int, str, str, str]
) -> None:
    api.aggregate(200, (201, "cancelled", "", STARVED), other)
    assert gate.problems(api, "sha") == [f"did not pass: {MACOS} (failure)"]


def test_a_real_failure_is_not_hidden_by_a_later_starved_run(api: FakeGitHub) -> None:
    api.aggregate(200, (201, "failure", "mac", ""))
    api.aggregate(300, (301, "cancelled", "", STARVED))
    assert gate.problems(api, "sha") == [f"did not pass: {MACOS} (failure)"]


def test_a_gate_that_failed_with_no_failed_job_blocks(api: FakeGitHub) -> None:
    api.aggregate(200, (201, "success", "mac", ""))
    assert gate.problems(api, "sha") == [f"did not pass: {MACOS} (failure)"]


def test_a_commit_whose_only_runs_were_starved_is_refused(api: FakeGitHub) -> None:
    api.checks = [check for check in api.checks if check[0] != MACOS]
    api.aggregate(200, (201, "cancelled", "", STARVED))
    assert gate.problems(api, "sha") == [f"never got a runner (run the workflow again): {MACOS}"]


def test_a_single_required_job_can_be_starved_too(api: FakeGitHub) -> None:
    api.checks.append([ENGINE, "github-actions", 200, "cancelled"])
    api.jobs[200] = [200, 1, ""]
    assert gate.problems(api, "sha") == [f"did not pass: {ENGINE} (cancelled)"]
    api.annotations[200] = STARVED
    assert gate.problems(api, "sha") == []


def test_running_absent_and_foreign_results_are_refused(api: FakeGitHub) -> None:
    api.checks = [check for check in api.checks if check[0] != ENGINE]
    api.checks.append([ENGINE, "another-app", 200, "success"])
    api.checks.append([MACOS, "github-actions", 201, None])
    assert gate.problems(api, "sha") == [
        f"still running (start the release again once they pass): {MACOS}",
        f"never ran on this commit: {ENGINE}",
    ]
