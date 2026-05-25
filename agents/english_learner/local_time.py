"""Timezone-aware date helpers.

The container may default to UTC; all user-facing "today" must be in TZ env var
(defaults to UTC if absent). Use this module instead of `date.today()` everywhere.
"""
import os
from datetime import date, datetime
from zoneinfo import ZoneInfo


def _tz() -> ZoneInfo:
    return ZoneInfo(os.environ.get("TZ", "UTC"))


def now() -> datetime:
    return datetime.now(_tz())


def today() -> date:
    return now().date()


def today_str() -> str:
    return today().isoformat()
