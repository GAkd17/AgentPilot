"""Reference dates from https://www.nyse.com/trade/hours-calendars."""

from datetime import UTC, datetime

import pytest
from rsi_arena.benchmarks.trading.calendar import decision_window, us_sessions

pytest.importorskip("exchange_calendars")


def test_us_sessions_include_open_endpoints_and_filter_closed_days():
    assert us_sessions("2026-11-25", "2026-11-30") == [
        "2026-11-25",
        "2026-11-27",
        "2026-11-30",
    ]
    assert us_sessions("2026-07-03", "2026-07-05") == []
    assert us_sessions("2026-03-06", "2026-03-06") == ["2026-03-06"]
    with pytest.raises(ValueError):
        us_sessions("2026-11-30", "2026-11-25")


@pytest.mark.parametrize(
    ("day", "close", "opening"),
    [
        ("2026-11-27", "2026-11-27T18:00", "2026-11-30T14:30"),  # early close
        ("2026-12-24", "2026-12-24T18:00", "2026-12-28T14:30"),  # Christmas
        ("2026-12-31", "2026-12-31T21:00", "2027-01-04T14:30"),  # New Year
        ("2026-03-06", "2026-03-06T21:00", "2026-03-09T13:30"),  # DST change
        ("2026-07-02", "2026-07-02T20:00", "2026-07-06T13:30"),  # July 3 observed
    ],
)
def test_close_to_next_open(day, close, opening):
    start, end, following = decision_window(day)
    assert start.tzinfo is end.tzinfo is UTC
    assert start == datetime.fromisoformat(close + "Z")
    assert end == datetime.fromisoformat(opening + "Z")
    assert following == opening[:10]


@pytest.mark.parametrize(
    "day", ["2026-02-30", "20260310", "2026-03-07", "2026-11-26", "2026-04-03", None]
)
def test_invalid_dates_and_market_closures_are_not_decision_days(day):
    with pytest.raises(ValueError):
        decision_window(day)
