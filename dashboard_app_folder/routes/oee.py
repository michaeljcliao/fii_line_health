from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, time, timedelta
from typing import Dict

from flask import Blueprint, current_app, jsonify, request

from agent_client import _fetch_line_log_data
from config import (
    BOTTLENECK_MACHINE_ID, IDEAL_BOARDS_PER_RUN_HOUR, 
    LINE_STATE_IDS, YIELD_MACHINE_IDS, OEE_LINES
)
from metrics.oee import _aggregation_windows, _line_oee_rows

bp = Blueprint("oee", __name__)

@bp.get("/api/line/oee")
def api_line_oee():
    """Aggregate bottleneck runtime, multi-station serial-number yield, and OEE."""
    granularity = (request.args.get("granularity") or "day").strip().lower()
    today = datetime.now().date()
    start_raw = (request.args.get("start_date") or today.isoformat()).strip()
    end_raw = (request.args.get("end_date") or start_raw).strip()
    try:
        start_day = datetime.strptime(start_raw, "%Y-%m-%d").date()
        end_day = datetime.strptime(end_raw, "%Y-%m-%d").date()
        if end_day < start_day:
            raise ValueError("end_date must be on or after start_date")
        if (end_day - start_day).days > 365:
            raise ValueError("date range cannot exceed 366 days")
        start_dt = datetime.combine(start_day, time.min)
        end_dt = datetime.combine(end_day + timedelta(days=1), time.min)
        windows = _aggregation_windows(granularity, start_dt, end_dt)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    # A one-day edge buffer allows a board that crosses the requested boundary
    # between cobots to be matched by serial number. Bucket assignment still
    # uses the final/latest discharge timestamp inside the requested range.
    fetch_start = start_dt - timedelta(days=1)
    fetch_end = end_dt + timedelta(days=1)
    payloads: Dict[str, dict] = {}
    failures: Dict[str, str] = {}

    line = request.args.get("line", "4")
    if line not in OEE_LINES:
        return jsonify({"error": f"Unknown OEE line: {line}"}), 400

    settings = OEE_LINES[line]
    bottleneck_id = settings["bottleneck_machine_id"]
    yield_ids = settings["yield_machine_ids"]
    ideal_rate = settings["ideal_boards_per_run_hour"]
    machine_ids = list(dict.fromkeys([bottleneck_id, *yield_ids]))

    with ThreadPoolExecutor(max_workers=len(machine_ids)) as executor:
        futures = {
            executor.submit(_fetch_line_log_data, machine_id, fetch_start, fetch_end): machine_id
            for machine_id in machine_ids
        }
        # payloads = {
        #   "demo_machine1": {"runtime": [...],  "board_results"; [...]},
        #   "demo_machine2": {"runtime": [...],  "board_results"; [...]}
        # }
        for future in as_completed(futures):
            machine_id = futures[future]
            try:
                payloads[machine_id] = future.result()
            except Exception:
                current_app.logger.exception("Failed to fetch runtime for %s", machine_id)
                failures[machine_id] = "Agent log data unavailable"

    if failures:
        return jsonify({
            "error": "One or more machine agents could not provide log data",
            "failures": failures,
        }), 502

    return jsonify({
        "granularity": granularity,
        "start_date": start_day.isoformat(),
        "end_date": end_day.isoformat(),
        "line": line,
        "machines": list(machine_ids),
        "line_state_machines": [bottleneck_id],
        "yield_machines": list(yield_ids),
        "line_state_rule": "Use bottleneck runtime state only",
        "yield_rule": "same serial on all yield stations; any NG fails; latest discharge assigns the bucket",
        "ideal_rate_boards_per_run_hour": IDEAL_BOARDS_PER_RUN_HOUR,
        "rows": _line_oee_rows(payloads, windows, bottleneck_id, yield_ids,  ideal_rate),
    })