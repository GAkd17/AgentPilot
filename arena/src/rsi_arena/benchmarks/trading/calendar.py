"""Regular XNYS sessions for time-gated US equity paper trading."""

from datetime import UTC, date, datetime
from functools import lru_cache


def _date(value: str) -> date:
    parsed = date.fromisoformat(value) if isinstance(value, str) else None
    if parsed is None or parsed.isoformat() != value:
        raise ValueError("Expected a YYYY-MM-DD date")
    return parsed


@lru_cache(maxsize=8)
def _calendar(first_year: int, last_year: int):
    try:
        from exchange_calendars import get_calendar
    except ImportError as exc:
        raise RuntimeError("US forward trading requires exchange-calendars") from exc

    # Explicit bounds avoid the library's moving default calendar range.
    # Pad to include non-session endpoints and the next session at year-end.
    return get_calendar(
        "XNYS",
        start=date(first_year - 1, 12, 1),
        end=date(last_year + 1, 1, 31),
    )


def us_sessions(start: str, end: str) -> list[str]:
    """Return scheduled US equity trading dates in the inclusive range."""
    first, last = _date(start), _date(end)
    if first > last:
        raise ValueError("Session range is reversed")
    calendar = _calendar(first.year, last.year)
    return [s.date().isoformat() for s in calendar.sessions_in_range(start, end)]


def decision_window(as_of: str) -> tuple[datetime, datetime, str]:
    """Return [close, next open) in UTC and the next session's ISO date."""
    day = _date(as_of)
    calendar = _calendar(day.year, day.year)
    if not calendar.is_session(as_of):
        raise ValueError(f"{as_of} is not an XNYS trading session")
    following = calendar.next_session(as_of)
    return (
        calendar.session_close(as_of).to_pydatetime().astimezone(UTC),
        calendar.session_open(following).to_pydatetime().astimezone(UTC),
        following.date().isoformat(),
    )
