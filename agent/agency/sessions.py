"""US trading sessions: which session a forecast belongs to and when it falls due.

A forecast is scored from the close of the session it was made in to the close H
sessions later, so holidays and weekends do not change its horizon. Holidays are
the NYSE's published rules; a session closed at short notice has no price, and a
forecast due on it stays pending (it is never estimated).
"""

from __future__ import annotations

from datetime import date, datetime, time
from functools import lru_cache
from zoneinfo import ZoneInfo

import numpy as np
from pandas.tseries.holiday import (AbstractHolidayCalendar, GoodFriday, Holiday, USLaborDay, USMartinLutherKingJr,
                                    USMemorialDay, USPresidentsDay, USThanksgivingDay, nearest_workday,
                                    sunday_to_monday)

NEW_YORK = ZoneInfo("America/New_York")
OPEN, CLOSE = time(9, 30), time(16, 0)
# By 20:30 New York both the stock close and the day's crypto bar (00:00 UTC) are final.
SETTLED = time(20, 30)
EPOCH = "2000-01-03"
# Closed for a whole day outside the rules: 11 September 2001, the funerals of four presidents, hurricane Sandy.
CLOSED = ["2001-09-11", "2001-09-12", "2001-09-13", "2001-09-14", "2004-06-11", "2007-01-02", "2012-10-29", "2012-10-30",
          "2018-12-05", "2025-01-09"]


class _Nyse(AbstractHolidayCalendar):
    rules = [
        Holiday("New Year", month=1, day=1, observance=sunday_to_monday),  # a Saturday is not moved to Friday
        USMartinLutherKingJr, USPresidentsDay, GoodFriday, USMemorialDay,
        Holiday("Juneteenth", month=6, day=19, start_date="2022-06-19", observance=nearest_workday),
        Holiday("Independence Day", month=7, day=4, observance=nearest_workday),
        USLaborDay, USThanksgivingDay,
        Holiday("Christmas", month=12, day=25, observance=nearest_workday),
    ]


@lru_cache(maxsize=1)
def _calendar() -> np.busdaycalendar:
    days = np.concatenate([_Nyse().holidays("2000-01-01", "2060-12-31").values.astype("datetime64[D]"), np.array(CLOSED, "datetime64[D]")])
    return np.busdaycalendar(holidays=days)


def is_session(d: date) -> bool:
    return bool(np.is_busday(np.datetime64(d, "D"), busdaycal=_calendar()))


def number(d: date) -> int:
    """Sessions since the epoch: consecutive sessions differ by exactly 1."""
    return int(np.busday_count(EPOCH, np.datetime64(d, "D"), busdaycal=_calendar()))


def add(d: date, n: int) -> date:
    """The session `n` sessions after `d` (from the next session if `d` is not one)."""
    return np.busday_offset(np.datetime64(d, "D"), n, roll="forward", busdaycal=_calendar()).astype(date)


def place(now: datetime) -> tuple[date, bool]:
    """(New York date, whether the market was open): only forecasts made in market hours are scored."""
    local = now.astimezone(NEW_YORK)
    return local.date(), is_session(local.date()) and OPEN <= local.time() < CLOSE


def settled_at(d: date) -> datetime:
    return datetime.combine(d, SETTLED, tzinfo=NEW_YORK)
