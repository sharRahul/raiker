"""The native sandbox offers background runs exactly where the
probe measured that a stopped run takes its whole process tree with it.

A background run outlives the request that started it, so a descendant the
boundary cannot reap would escape the sandbox's lifetime. The capability is
therefore derived from the ``descendant_reaped`` measurement and the boundary,
never from configuration. macOS's own sandbox is the exception: the runner ends
what a run leaves behind without being able to prove it, and a process it missed
is still inside the sandbox.
"""

from __future__ import annotations

import pytest

from raiker.execution.commands.backends.native import ENFORCED, NativeSandboxProof


def _proof(boundary: str, reaped: str, available: bool = True) -> NativeSandboxProof:
    return NativeSandboxProof(
        available=available, reason_code=None, boundary=boundary, checked_at="2026-12-05T00:00:00Z",
        observations={"descendant_reaped": reaped},
    )


@pytest.mark.parametrize("boundary", ["bubblewrap", "wsl_bubblewrap", "restricted_account", "macos_account"])
def test_a_boundary_that_reaps_the_tree_offers_background_and_a_terminal(boundary: str) -> None:
    features = _proof(boundary, ENFORCED).features
    assert features.background and features.pty and features.process_tree_stop


@pytest.mark.parametrize(
    ("boundary", "reaped", "available"),
    [
        ("bubblewrap", "not_proven", True),  # control arm failed: proves nothing
        ("bubblewrap", ENFORCED, False),  # probe says the boundary is unavailable
        ("seatbelt", "indeterminate", False),  # its own checks did not pass
        ("appcontainer", ENFORCED, True),  # never measured for background
    ],
)
def test_anything_less_stays_foreground_only(boundary: str, reaped: str, available: bool) -> None:
    features = _proof(boundary, reaped, available).features
    assert not features.background and not features.pty


def test_the_macos_sandbox_offers_both_without_claiming_a_proven_tree_stop() -> None:
    features = _proof("seatbelt", "indeterminate").features
    assert features.background and features.pty and features.input
    assert not features.process_tree_stop
