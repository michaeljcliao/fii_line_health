from __future__ import annotations

import traceback
from datetime import datetime, time, timedelta
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd
from sqlalchemy import text

from .config import DEBUG_STATE, MAX_ROWS, MYSQL_DB, THIS_MACHINE_NAME
from .db import _runtime_table_name, get_engine
from .time_utils import _clip_interval, _hour_from_timeid, _to_date

# Keep last counters per (machine_id, date, timeid)
_LAST_COUNTER_SNAP: Dict[Tuple[str, str, int], Dict[str, Any]] = {}
_LAST_STATE: Dict[str, str] = {}   # last known state per machine_id

# Combines consecutive segments of the same type when they touch or overlap (e.g. same "run")
def _merge_adjacent(segments: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    if not segments:
        return []
    merged = [segments[0]]
    for seg in segments[1:]:
        last = merged[-1]
        if seg["type"] == last["type"] and seg["start_dt"] <= last["end_dt"]:
            last["end_dt"] = max(last["end_dt"], seg["end_dt"])
            last["seconds"] = (last["end_dt"] - last["start_dt"]).total_seconds()
        else:
            merged.append(seg)
    return merged

def _bucket_segments(bucket_start: datetime, bucket_end: datetime,
                     run_s: float, standby_s: float, error_s: float, stop_s: float) -> List[Dict[str, Any]]:
    bucket_seconds = (bucket_end - bucket_start).total_seconds()

    # NEW mapping for dashboard:
    # standby -> idle
    # error + stop -> stop
    idle_s = max(0.0, float(standby_s or 0))
    stop2_s = max(0.0, float(error_s or 0)) + max(0.0, float(stop_s or 0))

    vals = [
        ("run",  max(0.0, float(run_s or 0))),
        ("idle", idle_s),
        ("stop", stop2_s),
    ]

    total = sum(v for _, v in vals)
    # when the hourly row has 0 usable seconds across all four counters
    if total <= 0:
        return [{
            "type": "gap",
            "start_dt": bucket_start,
            "end_dt": bucket_end,
            "seconds": bucket_seconds
        }]

    scale = 1.0
    if total > bucket_seconds:
        scale = bucket_seconds / total # scale it back

    cursor = bucket_start
    segs: List[Dict[str, Any]] = []
    for typ, v in vals:
        sec = v * scale
        if sec <= 0:
            continue
        s = cursor
        e = cursor + timedelta(seconds=sec)
        segs.append({"type": typ, "start_dt": s, "end_dt": e, "seconds": sec})
        cursor = e

    # fill the rest up with "gap"
    if cursor < bucket_end:
        segs.append({
            "type": "gap",
            "start_dt": cursor,
            "end_dt": bucket_end,
            "seconds": (bucket_end - cursor).total_seconds()
        })

    return segs

def _compute_window_segments(window_start: datetime, window_end: datetime, df: pd.DataFrame) -> Dict[str, Any]:
    window_seconds = max(1.0, (window_end - window_start).total_seconds())
    all_segs: List[Dict[str, Any]] = []

    for _, row in df.iterrows():
        try:
            d = _to_date(row["Date"])
            hour = _hour_from_timeid(row["TimeID"])
        except Exception:
            continue

        bucket_start = datetime.combine(d, time(0, 0, 0)) + timedelta(hours=hour)
        bucket_end = bucket_start + timedelta(hours=1)

        if bucket_end <= window_start or bucket_start >= window_end:
            continue

        bucket_segs = _bucket_segments(
            bucket_start, bucket_end,
            row.get("RunTime", 0),
            row.get("StandByTime", 0),
            row.get("ErrorTime", 0),
            row.get("StopTime", 0),
        )

        for seg in bucket_segs:
            # keeps only the part of a segment that falls inside the requested time window
            c = _clip_interval(seg["start_dt"], seg["end_dt"], window_start, window_end)
            if not c:
                continue
            ss, ee = c
            all_segs.append({
                "type": seg["type"],   # run/idle/stop/gap
                "start_dt": ss,
                "end_dt": ee,
                "seconds": (ee - ss).total_seconds(),
            })

    if not all_segs:
        all_segs = [{
            "type": "gap",
            "start_dt": window_start,
            "end_dt": window_end,
            "seconds": window_seconds
        }]
    else:
        all_segs.sort(key=lambda x: x["start_dt"]) # put the oldest first
        all_segs = _merge_adjacent(all_segs)

    totals = {"run": 0.0, "idle": 0.0, "stop": 0.0, "gap": 0.0}
    for seg in all_segs:
        totals[seg["type"]] = totals.get(seg["type"], 0.0) + float(seg["seconds"])

    known_total = totals["run"] + totals["idle"] + totals["stop"]
    run_rate = (totals["run"] / known_total) * 100.0 if known_total > 0 else 0.0

    # state = "Unknown"
    # for seg in reversed(all_segs):
    #     # skips gap and capitalize the first (stop to Stop) as the state
    #     # stays Unknown if all seg type is gap
    #     if seg["type"] != "gap":
    #         state = seg["type"].capitalize()
    #         break

    out_segments: List[Dict[str, Any]] = []
    for seg in all_segs:
        out_segments.append({
            "type": seg["type"],
            "seconds": round(seg["seconds"], 2),
            "pct": round((seg["seconds"] / window_seconds) * 100.0, 6),
            "start": seg["start_dt"].isoformat(timespec="seconds"),
            "end": seg["end_dt"].isoformat(timespec="seconds"),
        })

    # IMPORTANT: match NEW index.html keys
    return {
        "window_start": window_start.isoformat(timespec="seconds"),
        "window_end": window_end.isoformat(timespec="seconds"),
        "run_seconds": round(totals["run"], 2),
        "idle_seconds": round(totals["idle"], 2),
        "stop_seconds": round(totals["stop"], 2),
        "gap_seconds": round(totals["gap"], 2),
        "run_rate_percent": round(run_rate, 2),
        "state": None, # state, # ACTUALLY NEVER MAKES IT TO THE DASHBOARD
        "segments": out_segments,
    }

def _safe_int(x: Any) -> int:
    try:
        return int(float(x))
    except Exception:
        return 0

def _get_latest_runtime_row(engine, table_name: str) -> Optional[Dict[str, Any]]:
    sql = text(f"""
        SELECT Date, TimeID, RunTime, StandByTime, ErrorTime, StopTime
        FROM `{table_name}`
        ORDER BY Date DESC, TimeID DESC
        LIMIT 1
    """)
    df = pd.read_sql(sql, engine)
    if df.empty:
        return None

    r = df.iloc[0].to_dict()
    return {
        "date": _to_date(r["Date"]).isoformat(),
        "timeid": _safe_int(r["TimeID"]),
        "run": _safe_int(r.get("RunTime", 0)),
        "idle": _safe_int(r.get("StandByTime", 0)),
        "err": _safe_int(r.get("ErrorTime", 0)),
        "stop": _safe_int(r.get("StopTime", 0)),
    }

def _current_state_from_counter_deltas(machine_id: str, cur: Dict[str, Any]) -> str:
    # On the first poll of a new hour, it saves the reading as a baseline 
    # and returns the last known state, or "Unknown"
    key = (machine_id, cur["date"], cur["timeid"]) # timeid is the hour
    prev = _LAST_COUNTER_SNAP.get(key)

    if DEBUG_STATE:
        print("\n========== STATE DEBUG ==========")
        print(f"[DEBUG] Machine: {machine_id}")
        print(f"[DEBUG] Current snapshot: {cur}")
        print(f"[DEBUG] Snapshot key: {key}")
        print(f"[DEBUG] Previous snapshot: {prev}")

    if prev is None:
        # it saves the reading as a baseline and returns the last known state, or "Unknown"
        _LAST_COUNTER_SNAP[key] = cur
        state = _LAST_STATE.get(machine_id, "Unknown")
        if DEBUG_STATE:
            print("[DEBUG] First snapshot for this hour bucket.")
            print(f"[DEBUG] Returning last known state: {state}")
            print("=================================\n")
        return state

    d_run = max(0, cur["run"] - prev["run"])
    d_idle = max(0, cur["idle"] - prev["idle"])
    d_stop = max(0, (cur["err"] + cur["stop"]) - (prev["err"] + prev["stop"]))

    if DEBUG_STATE:
        print(f"[DEBUG] ΔRun   = {d_run}")
        print(f"[DEBUG] ΔIdle  = {d_idle}")
        print(f"[DEBUG] ΔStop  = {d_stop}")

    _LAST_COUNTER_SNAP[key] = cur

    deltas = {"Run": d_run, "Idle": d_idle, "Stop": d_stop}
    best_state = max(deltas, key=deltas.get)
    best_delta = deltas[best_state]

    if best_delta <= 0:
        state = _LAST_STATE.get(machine_id, "Unknown")
        if DEBUG_STATE:
            print("[DEBUG] No counter increased.")
            print(f"[DEBUG] Keeping last state: {state}")
            print("=================================\n")
        return state

    _LAST_STATE[machine_id] = best_state

    if DEBUG_STATE:
        print(f"[DEBUG] Selected state: {best_state}")
        print("=================================\n")

    return best_state

def machine_snapshot(machine_id: str, date_str: str, hours: str) -> dict:
    engine = get_engine()
    now = datetime.now()

    latest_table = _runtime_table_name(machine_id, now.date())

    live_state = "Unknown"
    try:
        cur = _get_latest_runtime_row(engine, latest_table)
        if cur is not None:
            live_state = _current_state_from_counter_deltas(machine_id, cur)
    except Exception as e:
        if DEBUG_STATE:
            print("[DEBUG] live_state failed:", repr(e))
            traceback.print_exc()
        live_state = _LAST_STATE.get(machine_id, "Unknown")

    if date_str:
        selected_day = datetime.strptime(date_str, "%Y-%m-%d").date()
        top_start = datetime.combine(selected_day, time(0, 0, 0)) # 00:00 of selected day
        top_end = top_start + timedelta(days=1) # 00:00 of next day
        week_end_day = selected_day # pick up the 7 days prior to this day (week_start_day)
        live_mode = False
        table_name = _runtime_table_name(machine_id, selected_day)
    else:
        hours = float(hours)
        top_end = now
        top_start = now - timedelta(hours=hours) # number of hours prior to now
        week_end_day = now.date()
        live_mode = True
        table_name = _runtime_table_name(machine_id, now.date())

    week_start_day = week_end_day - timedelta(days=6)
    
    # IMPORTANT: define this once; this is the day we show "today/selected" yield 
    # & hourly yield for
    active_yield_day = week_end_day

    # the -2 and +1 padding is unnecessary
    min_needed = min(top_start.date(), week_start_day) # - timedelta(days=2)
    max_needed = max(top_end.date(), week_end_day) # + timedelta(days=1)

    sql = text(f"""
        SELECT Date, TimeID, RunTime, StandByTime, ErrorTime, StopTime, YieldPass, YieldFailed
        FROM `{table_name}`
        WHERE Date BETWEEN :min_d AND :max_d
        ORDER BY Date DESC, TimeID DESC
        LIMIT :lim
    """)

    df = pd.read_sql(
        sql,
        engine,
        params={
            "min_d": min_needed.strftime("%Y-%m-%d"),
            "max_d": max_needed.strftime("%Y-%m-%d"),
            "lim": MAX_ROWS,
        },
    )

    # -----------------------------
    # Yield aggregation (daily + by-hour for active_yield_day)
    # -----------------------------
    df_y = df.copy()
    df_y["__d"] = pd.to_datetime(df_y["Date"], errors="coerce").dt.date
    df_y = df_y[df_y["__d"].notna()].copy()

    for col in ["YieldPass", "YieldFailed"]:
        if col in df_y.columns:
            df_y[col] = pd.to_numeric(df_y[col], errors="coerce").fillna(0)

    yield_daily = (
        df_y.groupby("__d")[["YieldPass", "YieldFailed"]]
        .sum()
        .to_dict("index") # keyed by the index, which is the date
    )

    # Daily yield (for the "yield" card)
    yp = float(yield_daily.get(active_yield_day, {}).get("YieldPass", 0.0))
    yf = float(yield_daily.get(active_yield_day, {}).get("YieldFailed", 0.0))
    den = yp + yf
    pass_pct = (yp / den) * 100.0 if den > 0 else 0.0

    # Hourly yield (24 bins) for active_yield_day
    ybh = [{"hour": h, "pass": 0, "failed": 0} for h in range(24)]
    try:
        df_yh = df_y[df_y["__d"] == active_yield_day].copy()

        if DEBUG_STATE:
            print("[YDBG] mode:", ("day" if date_str else "live"), "selected_date:", date_str or None)
            print("[YDBG] active_yield_day:", active_yield_day.isoformat())
            print("[YDBG] df_y rows:", len(df_y), "| df_yh rows:", len(df_yh))

        if not df_yh.empty:
            df_yh["__h"] = df_yh["TimeID"].apply(_hour_from_timeid)

            yh = df_yh.groupby("__h")[["YieldPass", "YieldFailed"]].sum()

            for h, row in yh.iterrows():
                hh = int(h)
                if 0 <= hh <= 23:
                    ybh[hh]["pass"] = int(float(row.get("YieldPass", 0.0)))
                    ybh[hh]["failed"] = int(float(row.get("YieldFailed", 0.0)))

            if DEBUG_STATE:
                nonzero = [(x["hour"], x["pass"], x["failed"]) for x in ybh if (x["pass"] or x["failed"])]
                print("[YDBG] nonzero hourly bins (up to 15):", nonzero[:15])
                print("[YDBG] hourly totals pass/failed:",
                        sum(x["pass"] for x in ybh), sum(x["failed"] for x in ybh))

                # small sample of source rows that actually contributed
                nz_src = df_yh[(df_yh["YieldPass"] > 0) | (df_yh["YieldFailed"] > 0)][
                    ["Date", "TimeID", "YieldPass", "YieldFailed"]
                ].head(10)
                if not nz_src.empty:
                    print("[YDBG] source nonzero rows head(10):\n", nz_src.to_string(index=False))

    except Exception as e:
        if DEBUG_STATE:
            print("[YDBG] yield_by_hour failed:", repr(e))
            traceback.print_exc()
        # keep ybh as zeros
    
    # -----------------------------
    # Runtime segments
    # -----------------------------
    top = _compute_window_segments(top_start, top_end, df)
    top["state"] = live_state  # override top state

    week_days: List[Dict[str, Any]] = []
    for i in range(7):
        d = week_start_day + timedelta(days=i)
        day_start = datetime.combine(d, time(0, 0, 0))
        day_end = day_start + timedelta(days=1)

        yrow = yield_daily.get(d, {"YieldPass": 0.0, "YieldFailed": 0.0})
        day_pass = float(yrow.get("YieldPass", 0.0))
        day_fail = float(yrow.get("YieldFailed", 0.0))
        day_den = day_pass + day_fail
        day_pass_pct = (day_pass / day_den) * 100.0 if day_den > 0 else 0.0

        if live_mode and d == now.date():
            day_end = now

        day_stats = _compute_window_segments(day_start, day_end, df)
        week_days.append({
            "date": d.isoformat(),
            "run_seconds": day_stats["run_seconds"],
            "idle_seconds": day_stats["idle_seconds"],
            "stop_seconds": day_stats["stop_seconds"],
            "run_rate_percent": day_stats["run_rate_percent"],
            "yield_pass": int(day_pass),
            "yield_failed": int(day_fail),
            "yield_pass_percent": round(day_pass_pct, 2),
        })

    return {
        "machine_id": machine_id,
        "machine_name": THIS_MACHINE_NAME,
        "db": MYSQL_DB,
        "mode": "day" if date_str else "live",
        "selected_date": date_str if date_str else None,
        "live_state": live_state,
        "top": top,
        "yield": {
            "date": active_yield_day.isoformat(),
            "pass": int(yp),
            "failed": int(yf),
            "pass_percent": round(pass_pct, 2),
        },
        "week": {
            "start_date": week_start_day.isoformat(),
            "end_date": week_end_day.isoformat(),
            "days": week_days,
        },
        "yield_by_hour": {
            "date": active_yield_day.isoformat(),
            "hours": ybh
        },
    }