"""BUG-194 item 1 — the native sandbox offers background runs exactly where the
probe measured that a stopped run takes its whole process tree with it.

A background run outlives the request that started it, so a descendant the
boundary cannot reap would escape the sandbox's lifetime. The capability is
therefore derived from the ``descendant_reaped`` measurement and the boundary,
never from configuration.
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
        ("seatbelt", ENFORCED, True),  # plain Seatbelt cannot hold a detached child
        ("appcontainer", ENFORCED, True),  # never measured for background
    ],
)
def test_anything_less_stays_foreground_only(boundary: str, reaped: str, available: bool) -> None:
    features = _proof(boundary, reaped, available).features
    assert not features.background and not features.pty
