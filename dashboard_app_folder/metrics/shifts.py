from datetime import date, datetime, timedelta
from typing import Dict, List, Tuple

from config import SHIFT_BOUNDARIES

def _parse_iso(dt_str: str) -> datetime:
    # "2026-11-26T14:30:00Z" -> "2026-11-26T14:30:00+00:00" -> 2026-11-26 14:30:00
    return datetime.fromisoformat(
        dt_str.replace("Z", "+00:00")
    ).replace(tzinfo=None)

def _clip_seconds(seg_start: datetime, seg_end: datetime, 
                  win_start: datetime, win_end: datetime) -> float:
    # segment vs the window: e.g. the machine run segment 1520-1540
    # the window (2nd shift) is 1530-2400
    # a0 is the later start 1530 a1 is the earlier end 1540
    # overlap 600 seconds
    a0 = max(seg_start, win_start)
    a1 = min(seg_end, win_end)
    if a1 <= a0:
        return 0.0
    return (a1 - a0).total_seconds()

def _shift_windows_for_date(d: date) -> List[Tuple[str, datetime, datetime]]:
    starts = [datetime.combine(d, boundary) for boundary in SHIFT_BOUNDARIES]
    ends = starts[1:] + [starts[0] + timedelta(days=1)]
    return list(zip(("3rd Shift", "1st Shift", "2nd Shift"), starts, ends))

def _sum_yield_hours_in_window(yield_by_hour: dict, win_start: datetime, win_end: datetime) -> Tuple[float, float]:
    """
    Sum pass / failed from hourly yield buckets, proportionally clipped to the window.

    Expected shape:
      {
        "date": "YYYY-MM-DD",
        "hours": [
          {"hour": 0, "pass": 10, "failed": 1},
          ...
        ]
      }
    """
    hours = (yield_by_hour or {}).get("hours")
    day_str = (yield_by_hour or {}).get("date")

    if not isinstance(hours, list) or not day_str:
        return 0.0, 0.0

    try:
        day0 = datetime.strptime(day_str, "%Y-%m-%d")
    except Exception:
        return 0.0, 0.0

    pass_sum = 0.0
    fail_sum = 0.0

    for rec in hours:
        try:
            h = int(rec.get("hour"))
        except Exception:
            continue

        if h < 0 or h > 23:
            continue

        bucket_start = day0 + timedelta(hours=h)
        bucket_end = bucket_start + timedelta(hours=1)

        overlap_sec = _clip_seconds(bucket_start, bucket_end, win_start, win_end)
        if overlap_sec <= 0:
            continue

        frac = overlap_sec / 3600.0
        pass_sum += float(rec.get("pass") or 0) * frac
        fail_sum += float(rec.get("failed") or 0) * frac

    return pass_sum, fail_sum

def _shift_yield_from_day_data(day_data: dict, win_start: datetime, win_end: datetime) -> Tuple[float, float]:
    """
    Compute shift yield the same way the frontend detail page does it:

    - Prefer yield_by_hour and clip to the shift window
    - If yield_by_hour is missing, fall back to proportional split of full-day yield
      based on overlap with the day
    """
    yield_by_hour = day_data.get("yield_by_hour") or {}

    hours = yield_by_hour.get("hours")
    if isinstance(hours, list) and len(hours) > 0:
        return _sum_yield_hours_in_window(yield_by_hour, win_start, win_end)


    # Fallback if hourly yield is unavailable:
    # proportionally split whole-day yield by shift duration
    daily_yield = day_data.get("yield") or {}
    day_str = (daily_yield.get("date") or
               yield_by_hour.get("date") or
               day_data.get("top", {}).get("window_start", "")[:10])

    try:
        day0 = datetime.strptime(day_str, "%Y-%m-%d")
    except Exception:
        return 0.0, 0.0

    day_start = day0
    day_end = day0 + timedelta(days=1)

    overlap_sec = _clip_seconds(day_start, day_end, win_start, win_end)
    if overlap_sec <= 0:
        return 0.0, 0.0

    frac = overlap_sec / 86400.0

    daily_pass = float(daily_yield.get("pass") or 0)
    daily_failed = float(daily_yield.get("failed") or 0)

    return daily_pass * frac, daily_failed * frac


def _compute_shift_rows_from_day(machine_id: str, machine_name: str, ymd: str, day_data: dict) -> List[dict]:
    """
    Take whole-day machine data and produce 3 rows, one per shift.
    """
    selected_date = datetime.strptime(ymd, "%Y-%m-%d").date()
    shifts = _shift_windows_for_date(selected_date)

    segments = day_data.get("top", {}).get("segments", []) or []

    rows = []
    for shift_name, win_start, win_end in shifts:
        run_sec = 0.0
        idle_sec = 0.0
        stop_sec = 0.0

        for seg in segments:
            seg_type = (seg or {}).get("type")
            seg_start_raw = (seg or {}).get("start")
            seg_end_raw = (seg or {}).get("end")
            if not seg_type or not seg_start_raw or not seg_end_raw:
                continue

            try:
                seg_start = _parse_iso(seg_start_raw)
                seg_end = _parse_iso(seg_end_raw)
            except Exception:
                continue

            ov = _clip_seconds(seg_start, seg_end, win_start, win_end)
            if ov <= 0:
                continue

            if seg_type == "run":
                run_sec += ov
            elif seg_type == "idle":
                idle_sec += ov
            elif seg_type == "stop":
                stop_sec += ov

        yield_pass, yield_failed = _shift_yield_from_day_data(day_data, win_start, win_end)
        yield_total = yield_pass + yield_failed

        total_shift_sec = max(1.0, (win_end - win_start).total_seconds())
        utilization_pct = (run_sec / total_shift_sec) * 100.0
        availability_pct = ((run_sec + idle_sec) / total_shift_sec) * 100.0

        rows.append({
            "machine_id": machine_id,
            "machine_name": machine_name,
            "date": ymd,
            "shift": shift_name,
            "shift_start": win_start.isoformat(sep=" "),
            "shift_end": win_end.isoformat(sep=" "),
            "run_seconds": round(run_sec, 2),
            "standby_seconds": round(idle_sec, 2),
            "stop_seconds": round(stop_sec, 2),
            "utilization_pct": round(utilization_pct, 2),
            "availability_pct": round(availability_pct, 2),
            "yield_pass": round(yield_pass),
            "yield_failed": round(yield_failed),
            "yield_total": round(yield_total),
        })

    return rows

def _aggregate_week_rows(rows: List[dict]) -> List[dict]:
    """
    Aggregate daily shift rows into weekly shift rows.

    Output grouping:
      machine_id + machine_name + shift

    For each group:
      - sum run / standby / stop seconds
      - sum yield_pass / yield_failed / yield_total
      - recalculate utilization_pct and availability_pct based on total time
      - use min shift_start and max shift_end across the week
    """
    grouped: Dict[Tuple[str, str, str], dict] = {}

    for r in rows:
        key = (r["machine_id"], r["machine_name"], r["shift"])

        if key not in grouped:
            grouped[key] = {
                "machine_id": r["machine_id"],
                "machine_name": r["machine_name"],
                "date": f'{r["date"]} to {r["date"]}',  # temp, update below
                "shift": r["shift"],
                "shift_start": r["shift_start"],
                "shift_end": r["shift_end"],
                "run_seconds": 0.0,
                "standby_seconds": 0.0,
                "stop_seconds": 0.0,
                "yield_pass": 0.0,
                "yield_failed": 0.0,
                "yield_total": 0.0,
                "_dates": [],
            }

        g = grouped[key]
        g["run_seconds"] += float(r.get("run_seconds") or 0)
        g["standby_seconds"] += float(r.get("standby_seconds") or 0)
        g["stop_seconds"] += float(r.get("stop_seconds") or 0)
        g["yield_pass"] += float(r.get("yield_pass") or 0)
        g["yield_failed"] += float(r.get("yield_failed") or 0)
        g["yield_total"] += float(r.get("yield_total") or 0)
        g["_dates"].append(r["date"])

        # keep earliest start / latest end for reference
        if r["shift_start"] < g["shift_start"]:
            g["shift_start"] = r["shift_start"]
        if r["shift_end"] > g["shift_end"]:
            g["shift_end"] = r["shift_end"]

    result: List[dict] = []

    for g in grouped.values():
        total_sec = g["run_seconds"] + g["standby_seconds"] + g["stop_seconds"]
        total_sec = max(total_sec, 1.0)

        utilization_pct = (g["run_seconds"] / total_sec) * 100.0
        availability_pct = ((g["run_seconds"] + g["standby_seconds"]) / total_sec) * 100.0

        all_dates = sorted(set(g.pop("_dates")))
        g["date"] = f"{all_dates[0]} to {all_dates[-1]}"

        g["run_seconds"] = round(g["run_seconds"], 2)
        g["standby_seconds"] = round(g["standby_seconds"], 2)
        g["stop_seconds"] = round(g["stop_seconds"], 2)
        g["utilization_pct"] = round(utilization_pct, 2)
        g["availability_pct"] = round(availability_pct, 2)
        g["yield_pass"] = round(g["yield_pass"])
        g["yield_failed"] = round(g["yield_failed"])
        g["yield_total"] = round(g["yield_total"])

        result.append(g)

    shift_order = {"3rd Shift": 0, "1st Shift": 1, "2nd Shift": 2}
    result.sort(key=lambda x: (x["machine_id"], shift_order.get(x["shift"], 999)))

    return result


def _period_bounds(d: date, mode: str) -> Tuple[date, date]:
    """Return the inclusive calendar bucket containing *d*."""
    if mode == "week":
        # the monday of that week to the sunday of that week
        start = d - timedelta(days=d.weekday())
        return start, start + timedelta(days=6)
    if mode == "month":
        # the 1st day of the month to the last day of the month
        start = d.replace(day=1)
        if start.month == 12:
            next_month = start.replace(year=start.year + 1, month=1)
        else:
            next_month = start.replace(month=start.month + 1)
        return start, next_month - timedelta(days=1)
    return d, d


def _aggregate_period_rows(rows: List[dict], mode: str) -> List[dict]:
    """Aggregate shift rows into calendar weeks or months."""
    grouped: Dict[Tuple[str, str, str, date], dict] = {}
    for row in rows:
        row_date = datetime.strptime(row["date"], "%Y-%m-%d").date()
        period_start, _ = _period_bounds(row_date, mode)
        key = (row["machine_id"], row["machine_name"], row["shift"], period_start)
        if key not in grouped:
            grouped[key] = {
                "machine_id": row["machine_id"], "machine_name": row["machine_name"],
                "date": "", "shift": row["shift"], "shift_start": row["shift_start"],
                "shift_end": row["shift_end"], "run_seconds": 0.0, "standby_seconds": 0.0,
                "stop_seconds": 0.0, "yield_pass": 0.0, "yield_failed": 0.0,
                "yield_total": 0.0, "_period_start": period_start, "_dates": [],
            }
        group = grouped[key]
        for field in ("run_seconds", "standby_seconds", "stop_seconds", "yield_pass", "yield_failed", "yield_total"):
            group[field] += float(row.get(field) or 0)
        group["shift_start"] = min(group["shift_start"], row["shift_start"])
        group["shift_end"] = max(group["shift_end"], row["shift_end"])
        group["_dates"].append(row_date)

    result: List[dict] = []
    for group in grouped.values():
        total = max(1.0, group["run_seconds"] + group["standby_seconds"] + group["stop_seconds"])
        group.pop("_period_start")
        dates = sorted(set(group.pop("_dates")))
        group["date"] = f"{dates[0].isoformat()} to {dates[-1].isoformat()}"
        group["utilization_pct"] = round(group["run_seconds"] / total * 100.0, 2)
        group["availability_pct"] = round((group["run_seconds"] + group["standby_seconds"]) / total * 100.0, 2)
        for field in ("run_seconds", "standby_seconds", "stop_seconds"):
            group[field] = round(group[field], 2)
        for field in ("yield_pass", "yield_failed", "yield_total"):
            group[field] = round(group[field])
        result.append(group)
    shift_order = {"3rd Shift": 0, "1st Shift": 1, "2nd Shift": 2}
    result.sort(key=lambda row: (row["machine_id"], row["date"], shift_order.get(row["shift"], 999)))
    return result

def _state_totals_from_day(day_data: dict) -> dict:
    totals = {"run": 0.0, "idle": 0.0, "stop": 0.0}
    for segment in day_data.get("top", {}).get("segments", []) or []:
        # these segments are a list of time intervals
        state = (segment or {}).get("type")
        if state not in totals:
            continue
        try:
            start = _parse_iso(segment["start"])
            end = _parse_iso(segment["end"])
        except (KeyError, TypeError, ValueError):
            continue
        totals[state] += max(0.0, (end - start).total_seconds())
    return totals

def _daterange(start_d: date, end_d: date):
    cur = start_d
    while cur <= end_d:
        yield cur
        cur += timedelta(days=1)
