"""What the README and the guides promise about getting Raiker."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NOT_PUBLISHED = "No installer has been published yet."


def test_readme_and_getting_started_agree_on_whether_installers_exist() -> None:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    guide = (ROOT / "docs/guide/getting-started.md").read_text(encoding="utf-8")
    assert (NOT_PUBLISHED in readme) == (NOT_PUBLISHED in guide)


def test_install_pages_do_not_link_to_one_fixed_release() -> None:
    # A fixed tag outlives its release: the 0.1.0 link led to a missing page.
    pages = [ROOT / "README.md", *(ROOT / "docs/guide").glob("*.md")]
    linked = re.compile(r"github\.com/sharRahul/raiker/releases/(tag|download)/", re.IGNORECASE)
    assert [p.name for p in pages if linked.search(p.read_text(encoding="utf-8"))] == []


def test_the_setup_scripts_the_readme_names_exist() -> None:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for name in ("setup-raiker.sh", "setup-raiker.ps1"):
        assert name in readme
        assert (ROOT / name).is_file()
