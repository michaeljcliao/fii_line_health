from bisect import bisect_right
from datetime import date, datetime, time, timedelta
from typing import Dict, List, Tuple

# from config import BOTTLENECK_MACHINE_ID, IDEAL_BOARDS_PER_RUN_HOUR, LINE_STATE_IDS, SHIFT_DEDUCTION_SECONDS, YIELD_MACHINE_IDS
from config import SHIFT_DEDUCTION_SECONDS
from metrics.shifts import _parse_iso, _shift_windows_for_date


def _floor_week(d: date) -> date:
    return d - timedelta(days=d.weekday())


def _next_month(dt: datetime) -> datetime:
    if dt.month == 12:
        return datetime(dt.year + 1, 1, 1)
    return datetime(dt.year, dt.month + 1, 1)


def _aggregation_windows(granularity: str, start_dt: datetime, end_dt: datetime) -> List[dict]:
    windows: List[dict] = []

    if granularity in ("shift_day", "shift_week"):
        day = start_dt.date()
        while datetime.combine(day, time.min) < end_dt:
            for shift, shift_start, shift_end in _shift_windows_for_date(day):
                clipped_start = max(start_dt, shift_start)
                clipped_end = min(end_dt, shift_end)
                if clipped_end <= clipped_start:
                    continue
                if granularity == "shift_day":
                    key = f"{day.isoformat()}|{shift}"
                    label = f"{day.isoformat()} {shift}"
                else:
                    week_start = _floor_week(day)
                    key = f"{week_start.isoformat()}|{shift}"
                    label = f"Week of {week_start.isoformat()} {shift}"
                windows.append({
                    "key": key, "label": label, "shift": shift,
                    "start": clipped_start, "end": clipped_end,
                })
            day += timedelta(days=1)

        if granularity == "shift_week":
            grouped: Dict[str, dict] = {}
            for window in windows:
                group = grouped.setdefault(window["key"], {
                    "key": window["key"], "label": window["label"],
                    "shift": window["shift"], "parts": [],
                    "start": window["start"], "end": window["end"],
                })
                group["parts"].append((window["start"], window["end"]))
                group["start"] = min(group["start"], window["start"])
                group["end"] = max(group["end"], window["end"])
            return sorted(grouped.values(), key=lambda item: (item["start"], item["shift"]))
        return windows

    cursor = datetime.combine(start_dt.date(), time.min)
    while cursor < end_dt:
        if granularity == "day":
            bucket_end = cursor + timedelta(days=1)
            key = label = cursor.date().isoformat()
        elif granularity == "week":
            cursor = datetime.combine(_floor_week(cursor.date()), time.min)
            bucket_end = cursor + timedelta(days=7)
            key = cursor.date().isoformat()
            label = f"Week of {key}"
        elif granularity == "month":
            cursor = datetime(cursor.year, cursor.month, 1)
            bucket_end = _next_month(cursor)
            key = label = cursor.strftime("%Y-%m")
        else:
            raise ValueError("granularity must be shift_day, shift_week, day, week, or month")

        win_start = max(start_dt, cursor)
        win_end = min(end_dt, bucket_end)
        if win_end > win_start:
            windows.append({"key": key, "label": label, "start": win_start, "end": win_end})
        cursor = bucket_end
    return windows


def _normalise_runtime(payloads: Dict[str, dict]) -> Dict[str, List[Tuple[datetime, datetime, str]]]:
    result: Dict[str, List[Tuple[datetime, datetime, str]]] = {}
    for machine_id in payloads: # loop through the keys
        rows = []
        for row in payloads[machine_id].get("runtime", []):
            try:
                start = _parse_iso(row["start_ts"])
                end = _parse_iso(row["end_ts"])
                state = str(row.get("state") or "UNKNOWN").upper()
            except (KeyError, TypeError, ValueError):
                continue
            if state not in ("RUN", "IDLE", "STOP"):
                state = "UNKNOWN"
            if end > start:
                rows.append((start, end, state))
        result[machine_id] = sorted(rows)
    return result


# def _line_state_seconds(
#     payload: Dict[str, dict],
#     runtime: Dict[str, List[Tuple[datetime, datetime, str]]],
#     parts: List[Tuple[datetime, datetime]],
# ) -> Dict[str, float]:
#     totals = {"RUN": 0.0, "IDLE": 0.0, "STOP": 0.0, "UNKNOWN": 0.0}
#     starts = {
#         machine_id: [row[0] for row in runtime[machine_id]]
#         for machine_id in payload
#     }
#     for part_start, part_end in parts:
#         boundaries = {part_start, part_end}
#         for rows in runtime.values():
#             for seg_start, seg_end, _ in rows:
#                 if seg_start < part_end and seg_end > part_start:
#                     boundaries.add(max(part_start, seg_start))
#                     boundaries.add(min(part_end, seg_end))
#         ordered = sorted(boundaries)
#         for left, right in zip(ordered, ordered[1:]):
#             if right <= left:
#                 continue
#             midpoint = left + (right - left) / 2
#             states = []
#             for machine_id in payload:
#                 index = bisect_right(starts[machine_id], midpoint) - 1
#                 state = None
#                 if index >= 0:
#                     seg_start, seg_end, candidate = runtime[machine_id][index]
#                     if seg_start <= midpoint < seg_end:
#                         state = candidate
#                 states.append(state)
#             if any(state == "STOP" for state in states):
#                 line_state = "STOP"
#             elif any(state in (None, "UNKNOWN") for state in states):
#                 line_state = "UNKNOWN"
#             elif all(state == "RUN" for state in states):
#                 line_state = "RUN"
#             else:
#                 line_state = "IDLE"
#             totals[line_state] += (right - left).total_seconds()
#     return totals


def _bottleneck_state_seconds(
    runtime: Dict[str, List[Tuple[datetime, datetime, str]]],
    parts: List[Tuple[datetime, datetime]],
    bottleneck_id: str
) -> Dict[str, float]:
    totals = {"RUN": 0.0, "IDLE": 0.0, "STOP": 0.0, "UNKNOWN": 0.0}
    rows = runtime[bottleneck_id]
    starts = [row[0] for row in rows]
    for part_start, part_end in parts:
        boundaries = {part_start, part_end}
        for seg_start, seg_end, _ in rows:
            if seg_start < part_end and seg_end > part_start:
                boundaries.add(max(part_start, seg_start))
                boundaries.add(min(part_end, seg_end))
        ordered = sorted(boundaries)
        for left, right in zip(ordered, ordered[1:]):
            if right <= left:
                continue
            midpoint = left + (right - left) / 2
            index = bisect_right(starts, midpoint) - 1
            state = "UNKNOWN"
            if index >= 0:
                seg_start, seg_end, candidate = rows[index]
                if seg_start <= midpoint < seg_end:
                    state = candidate if candidate in totals else "UNKNOWN"
            totals[state] += (right - left).total_seconds()
    return totals


def _completed_board_results(payloads: Dict[str, dict], yield_ids: List[str]) -> List[dict]:
    by_serial: Dict[str, Dict[str, dict]] = {}
    for machine_id in yield_ids:
        for row in payloads[machine_id].get("board_results", []):
            serial = str(row.get("serial_number") or "").strip()
            if not serial or str(row.get("action_name") or "") != "product_discharge":
                continue
            try:
                timestamp = _parse_iso(row["timestamp"])
            except (KeyError, TypeError, ValueError):
                continue
            machine_rows = by_serial.setdefault(serial, {})
            previous = machine_rows.get(machine_id)
            # Keep the latest result if a serial was discharged more than once.
            if previous is None or timestamp > previous["timestamp"]:
                machine_rows[machine_id] = {
                    "timestamp": timestamp,
                    "result": str(row.get("result") or "").upper(),
                }

    completed = []
    for serial, machine_rows in by_serial.items():
        if not all(machine_id in machine_rows for machine_id in yield_ids):
            continue
        completed.append({
            "serial_number": serial,
            "timestamp": max(machine_rows[m]["timestamp"] for m in yield_ids),
            "result": "NG" if any(machine_rows[m]["result"] == "NG" for m in yield_ids) else "OK",
        })
    return completed


def _window_contains(parts: List[Tuple[datetime, datetime]], timestamp: datetime) -> bool:
    return any(start <= timestamp < end for start, end in parts)


def _completed_shift_count(
    parts: List[Tuple[datetime, datetime]],
    as_of: datetime | None = None,
) -> int:
    """Count completed shift-end boundaries contained in the requested parts."""
    cutoff = as_of or datetime.now()
    completed_ends = set()
    for part_start, part_end in parts:
        day = datetime.combine(part_start.date(), time.min)
        while day < part_end:
            for _, _, shift_end in _shift_windows_for_date(day.date()):
                if part_start < shift_end <= part_end and shift_end <= cutoff:
                    completed_ends.add(shift_end)
            day += timedelta(days=1)
    return len(completed_ends)


def _line_oee_rows(payloads: Dict[str, dict], windows: List[dict],
                   bottleneck_id: str, yield_ids: List[str], ideal_rate: int) -> List[dict]:
    runtime = _normalise_runtime(payloads)
    boards = _completed_board_results(payloads, yield_ids)
    rows = []
    for window in windows:
        parts = window.get("parts") or [(window["start"], window["end"])]
        state_seconds = _bottleneck_state_seconds(runtime, parts, bottleneck_id)
        requested_deduction = _completed_shift_count(parts) * SHIFT_DEDUCTION_SECONDS
        deduction_seconds = requested_deduction if state_seconds["IDLE"] >= requested_deduction else 0.0
        state_seconds["IDLE"] -= deduction_seconds
        bucket_boards = [board for board in boards if _window_contains(parts, board["timestamp"])]
        yield_pass = sum(board["result"] == "OK" for board in bucket_boards)
        yield_failed = sum(board["result"] == "NG" for board in bucket_boards)
        total_yield = yield_pass + yield_failed
        known_seconds = state_seconds["RUN"] + state_seconds["IDLE"] + state_seconds["STOP"]
        total_seconds = max(
            1.0,
            sum((end - start).total_seconds() for start, end in parts) - deduction_seconds,
        )
        run_hours = state_seconds["RUN"] / 3600.0
        ideal_yield = run_hours * ideal_rate
        availability = state_seconds["RUN"] / total_seconds if total_seconds else 0.0
        performance = total_yield / ideal_yield if ideal_yield else 0.0
        quality = yield_pass / total_yield if total_yield else 0.0
        rows.append({
            "key": window["key"],
            "label": window["label"],
            "shift": window.get("shift"),
            "start": window["start"].isoformat(timespec="seconds"),
            "end": window["end"].isoformat(timespec="seconds"),
            "line_state_seconds": {key.lower(): round(value, 2) for key, value in state_seconds.items()},
            "total_seconds": round(total_seconds, 2),
            "coverage_pct": round((known_seconds / total_seconds) * 100.0, 2) if total_seconds else 0.0,
            "availability_pct": round(availability * 100.0, 2),
            "yield_pass": yield_pass,
            "yield_failed": yield_failed,
            "total_yield": total_yield,
            "ideal_yield": round(ideal_yield, 2),
            "performance_pct": round(performance * 100.0, 2),
            "quality_pct": round(quality * 100.0, 2),
            "oee_pct": round(availability * performance * quality * 100.0, 2),
        })
    return rows
