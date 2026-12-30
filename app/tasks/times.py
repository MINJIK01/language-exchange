"""Time display helpers for the task screens."""

from datetime import datetime
from zoneinfo import ZoneInfo


def local_time(clock_value: str, tz_name: str) -> str:
    """An ISO timestamp as 'YYYY-MM-DD HH:MM' in the viewer's time zone."""
    return (
        datetime.fromisoformat(clock_value).astimezone(ZoneInfo(tz_name)).strftime("%Y-%m-%d %H:%M")
    )


def local_date(clock_value: str, tz_name: str) -> str:
    """An ISO timestamp as 'YYYY-MM-DD' in the viewer's time zone."""
    return local_time(clock_value, tz_name)[:10]
