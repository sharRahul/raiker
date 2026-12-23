"""A directory link the current host can make."""

import sys
from pathlib import Path

import pytest


def link_directory(link: Path, target: Path) -> None:
    """A symlink, or on Windows without that right, a junction (which needs none)."""
    try:
        link.symlink_to(target, target_is_directory=True)
    except OSError:
        if sys.platform != "win32":
            raise
        import _winapi

        try:
            _winapi.CreateJunction(str(target), str(link))
        except OSError:
            pytest.skip("this host can make neither a directory link nor a junction")
