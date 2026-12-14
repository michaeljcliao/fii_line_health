from __future__ import annotations

from datetime import datetime, timedelta

import pandas as pd
from flask import Blueprint, current_app, jsonify, request
from sqlalchemy import text

from ..config import RUNTIME_LOG_BOARD_RES_LIMIT
from ..cycle_time import _cycle_stats
from ..db import get_engine
from .common import _ensure_this_machine

bp = Blueprint("logs", __name__)


@bp.get("/api/cycle_time/<machine_id>")
def api_cycle_time(machine_id: str):
    """Getting the cycle and gap data from the sn_capture and product_discharge"""
    bad = _ensure_this_machine(machine_id)
    if bad:
        return bad

    try:
        start_dt = datetime.fromisoformat(request.args["start"])
        end_dt = datetime.fromisoformat(request.args["end"])
        if (
            start_dt >= end_dt
            or end_dt - start_dt > timedelta(days=45)
        ):
            raise ValueError(
                "Range must be positive and no longer than 45 days"
            )

    except (KeyError, ValueError) as exc:
        return jsonify({"error": str(exc)}), 400

    try:
        result = _cycle_stats(
            start_dt=start_dt,
            end_dt=end_dt,
            live=request.args.get("live") == "1",
            weekdays_only=(
                request.args.get("weekdays_only") == "1"
            )
        )

        return jsonify(result)

    except Exception as exc:
        current_app.logger.exception(
            "Cycle-time calculation failed"
        )

        return jsonify({
            "error": "Cycle-time data unavailable",
            "detail": str(exc)
        }), 503

@bp.get("/api/log_data/<machine_id>")
def api_log_data(machine_id: str):
    """Return bounded runtimebylog and HS vision events to the central server."""
    bad = _ensure_this_machine(machine_id)
    if bad:
        return bad

    start_raw = (request.args.get("start") or "").strip()
    end_raw = (request.args.get("end") or "").strip()
    if not start_raw or not end_raw:
        return jsonify({"error": "start and end are required ISO datetimes"}), 400

    try:
        start_dt = datetime.fromisoformat(start_raw.replace("Z", "+00:00")).replace(tzinfo=None)
        end_dt = datetime.fromisoformat(end_raw.replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError as exc:
        return jsonify({"error": f"invalid start/end datetime: {exc}"}), 400

    if end_dt <= start_dt:
        return jsonify({"error": "end must be after start"}), 400
    if end_dt - start_dt > timedelta(days=370):
        return jsonify({"error": "requested range cannot exceed 370 days"}), 400

    engine = get_engine()
    runtime_sql = text("""
        SELECT start_ts, end_ts, state, duration_sec, duration_min,
                start_action, end_action
        FROM runtimebylog
        WHERE start_ts < :end_dt AND end_ts > :start_dt
        ORDER BY start_ts, end_ts
        LIMIT :lim
    """)
    board_sql = text("""
        SELECT timestamp, serial_number, action_name, result, source_file,
               board_enter_timestamp, vision_cycle_no
        FROM boardresult
        WHERE timestamp >= :start_dt AND timestamp < :end_dt
            AND action_name IN ('vision_start', 'vision_end')
        ORDER BY timestamp, id
        LIMIT :lim
    """)
    params = {"start_dt": start_dt, "end_dt": end_dt, "lim": RUNTIME_LOG_BOARD_RES_LIMIT}
    runtime_df = pd.read_sql(runtime_sql, engine, params=params)
    board_df = pd.read_sql(board_sql, engine, params=params)

    for col in ("start_ts", "end_ts"):
        if col in runtime_df:
            runtime_df[col] = pd.to_datetime(runtime_df[col]).dt.strftime("%Y-%m-%dT%H:%M:%S")
    for col in ("timestamp", "board_enter_timestamp"):
        board_df[col] = pd.to_datetime(board_df[col]).dt.strftime("%Y-%m-%dT%H:%M:%S")
    # keeps each nonmissing cell and replaces missing values such as NaN and NaT with None
    runtime_df = runtime_df.astype(object).where(pd.notna(runtime_df), None)
    board_df = board_df.astype(object).where(pd.notna(board_df), None)

    return jsonify({
        "machine_id": machine_id,
        "start": start_dt.isoformat(timespec="seconds"),
        "end": end_dt.isoformat(timespec="seconds"),
        # convert to a list consists of dicts (each row one dict)
        "runtime": runtime_df.to_dict("records"), 
        "board_results": board_df.to_dict("records"),
    })
    