from __future__ import annotations

from datetime import datetime, time, timedelta
from typing import Dict

import pandas as pd
from flask import Blueprint, jsonify, request
from sqlalchemy import text

from ..config import (
    ERROR_MAX_ROWS,
    ERROR_TABLE_BASE,
    ERROR_TOP_K,
    MYSQL_DB,
    THIS_MACHINE_NAME,
)
from ..db import _error_table_name, get_engine
from ..time_utils import _clip_interval, _combine_date_time
from .common import _ensure_this_machine

bp = Blueprint("errors", __name__)

@bp.get("/api/errors/<machine_id>")
def api_errors(machine_id: str):
    """
    A ranked list of the top error types, with occurence counts, total seconds, etc
    """
    bad = _ensure_this_machine(machine_id)
    if bad:
        return bad

    engine = get_engine()
    now = datetime.now()
    date_str = request.args.get("date", "").strip()

    if date_str:
        selected_day = datetime.strptime(date_str, "%Y-%m-%d").date()
        window_start = datetime.combine(selected_day, time(0, 0, 0))
        window_end = window_start + timedelta(days=1)
        ref_day = selected_day
        mode = "day"
    else:
        hours = float(request.args.get("hours", "24"))
        window_end = now
        window_start = now - timedelta(hours=hours)
        ref_day = now.date()
        mode = "live"

    min_d = (window_start.date() - timedelta(days=1)).strftime("%Y-%m-%d")
    max_d = (window_end.date() + timedelta(days=1)).strftime("%Y-%m-%d")

    table_name = _error_table_name(machine_id, ref_day)

    def _run_query(tbl: str) -> pd.DataFrame:
        sql = text(f"""
            SELECT
                ec.StartDate, ec.StartTime, ec.EndDate, ec.EndTime, ec.DescID, ec.ElapasedTime,
                ed.MValue, ed.Description
            FROM `{tbl}` ec
            LEFT JOIN errorcodedef ed ON ec.DescID = ed.ID
            WHERE ec.StartDate <= :max_d AND ec.EndDate >= :min_d
            ORDER BY ec.StartDate DESC, ec.StartTime DESC
            LIMIT :lim
        """)
        return pd.read_sql(sql, engine, 
                           params={"min_d": min_d, 
                                   "max_d": max_d, 
                                   "lim": ERROR_MAX_ROWS})

    try:
        df = _run_query(table_name)
    except Exception:
        # fallback to base
        df = _run_query(ERROR_TABLE_BASE)

    agg_seconds: Dict[str, float] = {}
    agg_counts: Dict[str, int] = {}
    total_events = 0

    for _, row in df.iterrows():
        try:
            sdt = _combine_date_time(row["StartDate"], row["StartTime"])
            edt = _combine_date_time(row["EndDate"], row["EndTime"])
        except Exception:
            continue

        if edt <= sdt:
            continue

        clipped = _clip_interval(sdt, edt, window_start, window_end)
        if not clipped: # the interval end is earlier than the start
            continue

        ss, ee = clipped
        sec = (ee - ss).total_seconds()
        if sec <= 0:
            continue

        mvalue = row.get("MValue", None)
        desc = row.get("Description", None)

        label_parts = []
        if isinstance(mvalue, str) and mvalue.strip():
            label_parts.append(mvalue.strip())
        if isinstance(desc, str) and desc.strip():
            label_parts.append(desc.strip())
        label = " - ".join(label_parts) if label_parts else f"DescID {row.get('DescID')}"

        agg_seconds[label] = agg_seconds.get(label, 0.0) + float(sec)
        agg_counts[label] = agg_counts.get(label, 0) + 1
        total_events += 1

        total_error_seconds = sum(agg_seconds.values())
        
        items = [{"label": k, "seconds": v, "count": int(agg_counts.get(k, 0))} for k, v in agg_seconds.items()]
        items.sort(key=lambda x: x["seconds"], reverse=True)
    
        top = items[:ERROR_TOP_K]
        rest = items[ERROR_TOP_K:]
    
        other_seconds = sum(x["seconds"] for x in rest)
        other_count = sum(x["count"] for x in rest)
        if other_seconds > 0:
            top.append({"label": "Other", "seconds": other_seconds, "count": other_count})

        # avoid division by 0, x["seconds"] will be 0 anyways
        den = total_error_seconds if total_error_seconds > 0 else 1.0
        for x in top:
            x["pct"] = round((x["seconds"] / den) * 100.0, 3)
    
        return jsonify({
            "machine_id": machine_id,
            "machine_name": THIS_MACHINE_NAME,
            "db": MYSQL_DB,
            "mode": mode,
            "selected_date": date_str if date_str else None,
            "window_start": window_start.isoformat(timespec="seconds"),
            "window_end": window_end.isoformat(timespec="seconds"),
            "total_error_seconds": round(total_error_seconds, 2),
            "total_events": int(total_events),
            "items": top,
        })

@bp.get("/api/errors/<machine_id>/detail")
def api_errors_detail(machine_id: str):
    """
    Individual error intervals with start time, end time, and duration
    """
    bad = _ensure_this_machine(machine_id)
    if bad:
        return bad

    engine = get_engine()
    now = datetime.now()
    date_str = request.args.get("date", "").strip()

    if date_str:
        day = datetime.strptime(date_str, "%Y-%m-%d").date()
        window_start = datetime.combine(day, time(0, 0))
        window_end = window_start + timedelta(days=1)
        ref_day = day
    else:
        window_end = now
        window_start = now - timedelta(hours=24)
        ref_day = now.date()

    table = _error_table_name(machine_id, ref_day)

    def _run_query(tbl: str) -> pd.DataFrame:
        sql = text(f"""
            SELECT
            ec.StartDate, ec.StartTime,
            ec.EndDate, ec.EndTime,
            ec.DescID,
            ed.MValue, ed.Description
            FROM `{tbl}` ec
            LEFT JOIN errorcodedef ed ON ec.DescID = ed.ID
            WHERE ec.StartDate <= :max_d
            AND ec.EndDate   >= :min_d
            ORDER BY ec.StartDate, ec.StartTime
        """)
        return pd.read_sql(sql, engine, 
                           params={"min_d": window_start.date(), 
                                   "max_d": window_end.date()})

    try:
        df = _run_query(table)
    except Exception:
        df = _run_query(ERROR_TABLE_BASE)

    intervals = []
    summary: Dict[str, Dict[str, float]] = {}

    for _, r in df.iterrows():
        try:
            s = _combine_date_time(r["StartDate"], r["StartTime"])
            e = _combine_date_time(r["EndDate"], r["EndTime"])
        except Exception:
            continue

        clipped = _clip_interval(s, e, window_start, window_end)
        if not clipped:
            continue

        s, e = clipped
        sec = (e - s).total_seconds()
        if sec <= 0:
            continue

        label = " - ".join(
            x for x in [r.get("MValue"), r.get("Description")] if isinstance(x, str) and x.strip()
        ) or f"DescID {r.get('DescID')}"

        intervals.append({
            "label": label,
            "start": s.isoformat(),
            "end": e.isoformat(),
            "seconds": round(sec, 2),
        })

        rec = summary.setdefault(label, {"count": 0, "seconds": 0.0})
        # changing rec below changes the summary[label] value in the summary
        # dict itself, NOT A COPY
        rec["count"] += 1
        rec["seconds"] += sec

    table_rows = [{"label": k, "count": v["count"], "seconds": round(v["seconds"], 2)} for k, v in summary.items()]
    table_rows.sort(key=lambda x: x["seconds"], reverse=True)

    return jsonify({
        "machine_id": machine_id,
        "window_start": window_start.isoformat(),
        "window_end": window_end.isoformat(),
        "intervals": intervals,
        "table": table_rows,
    })