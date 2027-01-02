"""An instruction is the owner's request, not a fact Raiker should remember."""

from __future__ import annotations

import pytest

from raiker.memory.entity_extraction import reads_as_request


@pytest.mark.parametrize(
    "text",
    [
        "The average function is wrong. Read the code, then fix the bug in the file.",
        "Add a median function to stats.py",
        "Please review my changes. The branch is ready.",
        "Now refactor this module",
    ],
)
def test_an_instruction_is_a_request(text: str) -> None:
    assert reads_as_request(text)


@pytest.mark.parametrize(
    "text",
    [
        "Test runner is pytest",
        "Design lead is Priya",
        "Raiker uses SQLCipher",
        "Open source is the licence model",
    ],
)
def test_a_fact_that_starts_with_the_same_word_is_still_a_fact(text: str) -> None:
    assert not reads_as_request(text)
