from datetime import date, datetime
from zoneinfo import ZoneInfo


def today_local(timezone: str = "") -> date:
    """Today's date as the user experiences it (not UTC)."""
    if timezone:
        return datetime.now(ZoneInfo(timezone)).date()
    return datetime.now().astimezone().date()


def parse_day(value: str | None) -> date | None:
    """Parse 'YYYY-MM-DD'; return None if missing or invalid."""
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None
