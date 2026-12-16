from __future__ import annotations

import threading
from datetime import datetime

import statistics
from time import monotonic

from sqlalchemy import text

from .config import (
    CYCLE_LIVE_SAMPLE,
    CYCLE_LIVE_EVENT_LIMIT,
    CYCLE_HIST_EVENT_LIMIT,
    CYCLE_CACHE_LIMIT,
)
from .db import get_engine

_CYCLE_CACHE = {}
# The lock protects the cache lookup and save, it is released during MySQL query
# and calculation, so another request can check the cache
_CYCLE_CACHE_LOCK = threading.Lock()

def _cycle_stats(
    start_dt: datetime,
    end_dt: datetime,
    live: bool,
    weekdays_only: bool
) -> dict:

    key = (
        start_dt.isoformat(),
        "live" if live else end_dt.isoformat(),
        live,
        weekdays_only
    )

    # Cache live results for 30 seconds,
    # historical results for 5 minutes.
    with _CYCLE_CACHE_LOCK: # acquire the lock before entering the code block
        cached = _CYCLE_CACHE.get(key)
        if cached:
            max_age = 30 if live else 300
            # monotonic() is the current reading of an arbitrary timer
            # cached[0] is the cached tuple's saved timestamp
            # monotonic() - cached[0] is the entry's age in seconds
            if monotonic() - cached[0] < max_age:
                return cached[1]

    # Fetch events from boardresult.
    # Live mode retrieves the latest events first.
    sql = text(f"""
        SELECT
            timestamp,
            serial_number,
            action_name,
            result,
            id
        FROM boardresult
        WHERE action_name IN (
            'sn_capture',
            'product_discharge'
        )
        AND timestamp >= :start_dt
        AND timestamp < :end_dt
        ORDER BY
            timestamp {'DESC' if live else 'ASC'},
            id {'DESC' if live else 'ASC'}
        LIMIT :lim
    """)

    params = {
        "start_dt": start_dt,
        "end_dt": end_dt,
        "lim": (
            CYCLE_LIVE_EVENT_LIMIT
            if live
            # The historical query asks for up to 200,001 rows so 
            # it can tell whether the window exceeds the limit
            # The extra row, if exists, tells you there are rows left out without
            # using a separate COUNT(*) query
            else CYCLE_HIST_EVENT_LIMIT + 1
        )
    }

    with get_engine().connect() as conn:
        events = list(
            conn.execute(sql, params).mappings()
        )

    # live query fetch newest first but now flip it to match sn_capture with product_discharge
    if live:
        events.reverse()

    truncated = (
        not live
        and len(events) > CYCLE_HIST_EVENT_LIMIT
    )

    if truncated:
        events = events[:CYCLE_HIST_EVENT_LIMIT]

    # Pair capture and discharge events.
    pending = None
    completed = []
    invalid = 0

    for row in events:
        ts = row["timestamp"]
        action = row["action_name"]
        sn = str(row["serial_number"] or "").strip()

        if action == "sn_capture":

            if pending is not None:
                invalid += 1

            pending = (ts, sn, row["result"] == "IGNORED")

        elif action == "product_discharge":
        
            if pending is None:
                invalid += 1
                continue

            start, captured_sn, ignored = pending
            pending = None

            seconds = (ts - start).total_seconds()
            
            if (
                seconds <= 0
                or (not captured_sn and not ignored)
                or (sn and captured_sn and sn != captured_sn)
            ):
                invalid += 1
                continue

            if weekdays_only and ts.weekday() >= 5:
                continue

            completed.append((start, ts, seconds))

    # Keep the latest 50 completed cycles.
    if live:
        completed = completed[-CYCLE_LIVE_SAMPLE:]

    cycles = [row[2] for row in completed] # row[2] is the duration_seconds
    
    # Calculate inter-cycle gaps.
    # 50 consecutive cycles produce 49 gaps.
    gap_records = []

    for older, newer in zip(
        completed,
        completed[1:]
    ):
        gap_seconds = (
            newer[0] - older[1] # capture time of newer - discharge time of older
        ).total_seconds()

        if gap_seconds >= 0:
            gap_records.append({
                "timestamp": newer[0].isoformat(
                    timespec="seconds"
                ),
                "seconds": round(gap_seconds, 2)
            })

    gaps = [
        row["seconds"]
        for row in gap_records
    ]

    # Linear-interpolation percentile.
    def percentile(values, fraction): # values are a list of value, fraction is the percentile
        if not values:
            return None

        values = sorted(values)
        position = fraction * (len(values) - 1) # could be float

        lower = int(position) # find the floor of the position
        upper = min(lower + 1, len(values) - 1)

        result = (
            values[lower]
            + (values[upper] - values[lower])
            * (position - lower)
        )

        return round(result, 2)

    # not truncated: if the request window contains more than the hist_limit
    # the dashboard doesn’t receive statistics that would describe only the 
    # oldest part of the selected window

    # Gap trend:
    # Compare older half with newer half.
    gap_trend_pct = None

    if len(gaps) >= 10 and not truncated:
        mid = len(gaps) // 2

        old_avg = statistics.mean(gaps[:mid])
        new_avg = statistics.mean(gaps[mid:])

        if old_avg > 0:
            gap_trend_pct = round(
                (new_avg / old_avg - 1) * 100,
                1
            )

    avg_ct = (
        statistics.mean(cycles)
        if cycles and not truncated
        else None
    )

    valid_gaps = bool(gaps) and not truncated

    payload = {
        "available": avg_ct is not None,

        # Cycle time statistics
        "avg_sec": (
            round(avg_ct, 2)
            if avg_ct is not None
            else None
        ),

        "median_sec": (
            round(statistics.median(cycles), 2)
            if cycles and not truncated
            else None
        ),

        "p90_sec": (
            percentile(cycles, 0.90)
            if not truncated
            else None
        ),

        "capacity_uph": (
            round(3600 / avg_ct, 2)
            if avg_ct
            else None
        ),

        # Gap statistics
        "gap_avg_sec": (
            round(statistics.mean(gaps), 2)
            if valid_gaps
            else None
        ),

        "gap_min_sec": (
            round(min(gaps), 2)
            if valid_gaps
            else None
        ),

        "gap_max_sec": (
            round(max(gaps), 2)
            if valid_gaps
            else None
        ),

        "gap_median_sec": (
            round(statistics.median(gaps), 2)
            if valid_gaps
            else None
        ),

        "gap_q1_sec": (
            percentile(gaps, 0.25)
            if not truncated
            else None
        ),

        "gap_q3_sec": (
            percentile(gaps, 0.75)
            if not truncated
            else None
        ),

        "gap_p90_sec": (
            percentile(gaps, 0.90)
            if not truncated
            else None
        ),

        # Individual timestamped gaps
        "gap_points": (
            gap_records if not truncated else []
        ),

        "gap_count": len(gaps),
        "gap_trend_pct": gap_trend_pct,

        # Metadata
        "sample_count": len(cycles),
        "invalid_event_pairs": invalid,
        "truncated": truncated,
        "sampling": (
            "last_50" if live else "all_in_window"
        ),

        "start": start_dt.isoformat(
            timespec="seconds"
        ),

        "end": end_dt.isoformat(
            timespec="seconds"
        ),

        "as_of": datetime.now().isoformat(
            timespec="seconds"
        )
    }

    with _CYCLE_CACHE_LOCK:
        # the cache_limit cap keep the cache from growing indefinitely
        if len(_CYCLE_CACHE) > CYCLE_CACHE_LIMIT:
            _CYCLE_CACHE.clear()

        # saving the results
        _CYCLE_CACHE[key] = (
            monotonic(),
            payload
        )

    return payload
