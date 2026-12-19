"""Cron and interval cadences for repeating tasks, as Claude Code offers."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from raiker.control.views.tasks import TASK_RECURRENCES
from raiker.tasks.schedule import (
    custom_interval,
    is_repeating,
    next_occurrence,
    parse_cron,
    schedule_terms,
)

AT = datetime(2026, 12, 19, 8, 0, tzinfo=UTC)  # a Saturday


@pytest.mark.parametrize(
    ("value", "gap"),
    [
        ("every:10m", timedelta(minutes=10)),
        ("every:2h", timedelta(hours=2)),
        ("every:3d", timedelta(days=3)),
    ],
)
def test_an_interval_is_read(value: str, gap: timedelta) -> None:
    assert custom_interval(value) == gap
    assert is_repeating(value)
    assert value in TASK_RECURRENCES


@pytest.mark.parametrize(
    "value",
    [
        "every:5m",
        "every:0h",
        "every:90d",
        "every:1w",
        "cron:* * * * *",
        "cron:1 2 3",
        "cron:61 * * * *",
    ],
)
def test_too_tight_or_malformed_is_refused(value: str) -> None:
    assert not is_repeating(value)
    assert value not in TASK_RECURRENCES


def test_an_interval_steps_from_its_anchor() -> None:
    anchor = "2026-12-19T08:00:00Z"
    assert next_occurrence(anchor, "every:90m", None, AT) == AT + timedelta(minutes=90)


def test_cron_weekdays_at_nine_in_the_owners_zone() -> None:
    anchor = "2026-12-19T00:00:00Z"
    nxt = next_occurrence(anchor, "cron:0 9 * * 1-5", "America/New_York", AT)
    # Saturday → Monday 21 Dec, 09:00 New York = 14:00 UTC.
    assert nxt == datetime(2026, 12, 21, 14, 0, tzinfo=UTC)


def test_cron_steps_and_lists() -> None:
    assert parse_cron("cron:*/15 8,17 * * *") is not None
    nxt = next_occurrence("2026-12-19T00:00:00Z", "cron:*/15 8,17 * * *", None, AT)
    assert nxt == AT + timedelta(minutes=15)


def test_a_cron_task_stores_its_first_slot() -> None:
    terms = schedule_terms(
        recurrence="cron:30 6 1 * *",
        scheduled_at="2026-12-19T08:00:00Z",
        timezone=None,
        run_until=None,
        missed_runs=None,
    )
    assert terms.first_run == "2027-01-01T06:30:00Z"
