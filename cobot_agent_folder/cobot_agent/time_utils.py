from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Any, Optional, Tuple

import pandas as pd


def _to_date(obj: Any) -> date:
    if obj is None or (isinstance(obj, float) and pd.isna(obj)):
        raise ValueError("Date is NULL")

    if isinstance(obj, date) and not isinstance(obj, datetime):
        return obj

    if isinstance(obj, datetime):
        return obj.date()

    if isinstance(obj, str):
        return datetime.strptime(obj.strip(), "%Y-%m-%d").date()

    raise ValueError(f"Unsupported DATE type: {type(obj)} -> {obj}")


def _to_time(obj: Any) -> time:
    if obj is None or (isinstance(obj, float) and pd.isna(obj)):
        raise ValueError("Time is NULL")

    if isinstance(obj, time):
        return obj

    if isinstance(obj, timedelta):
        sec = int(obj.total_seconds())
        sec = max(0, sec)
        h = (sec // 3600) % 24
        m = (sec % 3600) // 60
        s = sec % 60
        return time(h, m, s)

    if isinstance(obj, str):
        s = obj.strip()
        if "day" in s:
            td = pd.to_timedelta(s)
            return _to_time(td)
        return datetime.strptime(s, "%H:%M:%S").time()

    raise ValueError(f"Unsupported TIME type: {type(obj)} -> {obj}")


def _combine_date_time(d_obj: Any, t_obj: Any) -> datetime:
    d = _to_date(d_obj)

    if isinstance(t_obj, timedelta):
        return datetime.combine(d, time(0, 0, 0)) + t_obj

    if isinstance(t_obj, str) and "day" in t_obj:
        td = pd.to_timedelta(t_obj.strip())
        return datetime.combine(d, time(0, 0, 0)) + td

    t = _to_time(t_obj)
    return datetime.combine(d, t)


def _hour_from_timeid(timeid: Any) -> int:
    h = int(timeid)
    if 1 <= h <= 24:
        return h - 1
    return max(0, min(23, h))


def _clip_interval(s: datetime, e: datetime, a: datetime, b: datetime) -> Optional[Tuple[datetime, datetime]]:
    ss = max(s, a)
    ee = min(e, b)
    if ee <= ss:
        return None
    return ss, ee
