import csv
import io
import re
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime
from typing import Dict, List, Tuple

import requests
from flask import Blueprint, Response, current_app, jsonify, request, send_file

from agent_client import _fetch_machine_day, fetch_station_archive, upload_station_file
from config import OEE_LINES, MACHINES
from metrics.shifts import (
    _aggregate_period_rows, _compute_shift_rows_from_day, _daterange,
    _period_bounds, _state_totals_from_day,
)

bp = Blueprint("exports", __name__)

@bp.post("/api/files/upload")
def api_upload_to_stations():
    uploaded = request.files.get("file")
    machines_raw = request.form.get("machines", "")

    if uploaded is None or not uploaded.filename:
        return jsonify({"error": "No file supplied"}), 400

    machine_ids = [m.strip() for m in machines_raw.split(",") if m.strip()]
    invalid = [m for m in machine_ids if m not in FILE_STATIONS]

    if invalid:
        return jsonify({"error": "Invalid machines", "invalid": invalid}), 400

    file_data = uploaded.read()
    results = []

    for machine_id in machine_ids:
        try:
            response = upload_station_file(
                machine_id, uploaded.filename, file_data,
                uploaded.mimetype or "application/octet-stream",
            )

            results.append({
                "machine_id": machine_id,
                "ok": response.ok,
                "status": response.status_code,
            })
        except requests.RequestException:
            current_app.logger.exception("Station upload failed for %s", machine_id)
            results.append({
                "machine_id": machine_id,
                "ok": False,
            })

    return jsonify({
        "ok": all(result["ok"] for result in results),
        "results": results,
    })

def _attachment_filename(response: requests.Response, fallback: str) -> str:
    disposition = response.headers.get("Content-Disposition", "")
    match = re.search(r'filename\*?=(?:UTF-8\'\')?["\']?([^"\';]+)', disposition, re.IGNORECASE)
    if not match:
        return fallback
    # Keep station-provided names from creating paths inside the combined archive.
    return match.group(1).strip().replace("\\", "/").rsplit("/", 1)[-1]

def collect_station_exports(machine_ids: List[str]) -> Tuple[io.BytesIO, str]:
    """Request an export ZIP from each station and combine them into one ZIP."""
    # in-memory binary stream to read, write and manipulate raw bytes as if they are physical files
    combined = io.BytesIO()

    with zipfile.ZipFile(combined, "w",  compression=zipfile.ZIP_DEFLATED) as outer_zip:
        for machine_id in machine_ids:
            try:
                response = fetch_station_archive(machine_id)
                # The commented below is for double zip
                # archive_name = _attachment_filename(response, f"{machine_id}_export.zip")
                # # a folder path inside outer_zip
                # outer_zip.writestr(f"{machine_id}/{archive_name}", response.content)
            except requests.RequestException:
                # current_app is a proxy object pointing to the active app handling
                # the current request or CLI command
                current_app.logger.exception("Station archive unavailable for %s", machine_id)

            # The below flattens the zipfiles inside the zipfile
            try:
                station_files = []
                seen_paths = set()

                with zipfile.ZipFile(io.BytesIO(response.content)) as station_zip:
                    # infolist() returns a list of ZipInfo objects to inspect metadata
                    for member in station_zip.infolist():
                        if member.is_dir():
                            continue

                        name = member.filename
                        parts = name.split("/")
                        if (
                            any(part in ("", ".", "..") for part in parts)
                            or "\\" in name
                            or ":" in name
                        ):
                            raise ValueError(f"Invalid archive path: {name!r}")

                        path_key = name.casefold() # aggressively converts to lowercase
                        if path_key in seen_paths:
                            raise ValueError(f"Duplicate archive path: {name!r}")

                        seen_paths.add(path_key)
                        station_files.append((name, station_zip.read(member)))

            except (zipfile.BadZipFile, ValueError, RuntimeError, NotImplementedError):
                current_app.logger.exception(
                    "Could not read station archive for %s", machine_id
                )
                continue

            for name, content in station_files:
                outer_zip.writestr(f"{machine_id}/{name}", content)

    # writing the Zip leaves the buffer's cursor at the end, so seek(0) rewinds it
    combined.seek(0)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return combined, f"station_exports_{timestamp}.zip"
            
@bp.get("/api/export/stations")
def api_export_stations():
    machines_raw = (request.args.get("machines") or "").strip()
    machine_ids = [m.strip() for m in machines_raw.split(",") if m.strip()]

    if not machine_ids:
        return jsonify({"error": "Select at least one station"}), 400

    invalid = [m for m in machine_ids if m not in FILE_STATIONS]
    if invalid:
        return jsonify({"error": "Invalid machines", "invalid": invalid}), 400

    archive, filename = collect_station_exports(machine_ids)
    return send_file(
        archive,
        mimetype="application/zip",
        as_attachment=True, # force a file download
        download_name=filename,
    )

@bp.get("/api/export/shifts")
def api_export_shifts():
    """
    CSV export endpoint.

    Query params:
      mode=day, week, or month
      machines=screw1,cobot1
      start_date=YYYY-MM-DD
      end_date=YYYY-MM-DD
    """
    mode = (request.args.get("mode") or "day").strip().lower()
    machines_raw = (request.args.get("machines") or "").strip()

    if machines_raw:
        requested_machines = [m.strip() for m in machines_raw.split(",") if m.strip()]
    else:
        requested_machines = list(MACHINES.keys())

    invalid = [m for m in requested_machines if m not in MACHINES]
    if invalid:
        return jsonify({"error": "Invalid machine ids", "invalid": invalid, "valid": list(MACHINES.keys())}), 400

    dates_to_export: List[date] = []

    try:
        if mode not in {"day", "week", "month"}:
            return jsonify({"error": "mode must be 'day', 'week', or 'month'"}), 400
        start_date_raw = request.args.get("start_date")
        end_date_raw = request.args.get("end_date")
        if not start_date_raw or not end_date_raw:
            return jsonify({"error": "start_date and end_date are required"}), 400
        start_d = datetime.strptime(start_date_raw, "%Y-%m-%d").date()
        end_d = datetime.strptime(end_date_raw, "%Y-%m-%d").date()
        if end_d < start_d:
            return jsonify({"error": "end_date must be >= start_date"}), 400
        dates_to_export = list(_daterange(start_d, end_d))

    except ValueError as e:
        return jsonify({"error": f"Invalid date format: {e}"}), 400

    rows: List[dict] = []
    errors: List[dict] = []

    for machine_id in requested_machines:
        machine_name = MACHINES[machine_id]["machine_name"]

        for d in dates_to_export:
            ymd = d.isoformat()
            try:
                day_data = _fetch_machine_day(machine_id, ymd)
                # take whole day data and produce 3 rows, one per shift
                rows.extend(
                    _compute_shift_rows_from_day(machine_id, machine_name, ymd, day_data))
            except Exception:
                current_app.logger.exception("Failed to fetch shift data for %s on %s", machine_id, ymd)
                errors.append({
                    "machine_id": machine_id,
                    "date": ymd,
                    "error": "Machine day data unavailable",
                })

    if mode in {"week", "month"}:
        rows = _aggregate_period_rows(rows, mode)

    output = io.StringIO()
    writer = csv.writer(output)

    writer.writerow([
        "machine_id",
        "machine_name",
        "date",
        "shift",
        "shift_start",
        "shift_end",
        "run_seconds",
        "standby_seconds",
        "stop_seconds",
        "utilization_pct",
        "availability_pct",
        "yield_pass",
        "yield_failed",
        "yield_total",
    ])

    for r in rows:
        writer.writerow([
            r["machine_id"],
            r["machine_name"],
            r["date"],
            r["shift"],
            r["shift_start"],
            r["shift_end"],
            r["run_seconds"],
            r["standby_seconds"],
            r["stop_seconds"],
            r["utilization_pct"],
            r["availability_pct"],
            r["yield_pass"],
            r["yield_failed"],
            r["yield_total"],
        ])

    if errors:
        writer.writerow([])
        writer.writerow(["EXPORT_ERRORS"])
        writer.writerow(["machine_id", "date", "error"])
        for err in errors:
            writer.writerow([err["machine_id"], err["date"], err["error"]])

    # getvalue() return bytes containing the entire contents of the buffer
    csv_text = output.getvalue()
    output.close()

    range_start = dates_to_export[0].isoformat()
    range_end = dates_to_export[-1].isoformat()
    filename = f"shift_export_{mode}_{range_start}_to_{range_end}.csv"

    # csv.writer already writes to StringIO; if to call send_file(), it has to be
    # wrapped in BytesIO again
    return Response(
        csv_text,
        mimetype="text/csv",
        headers={
            "Content-Disposition": f'attachement; "filename={filename}"'
        },
    )

@bp.get("/api/export/report-data")
def api_export_report_data():
    """Return bucketed state totals used by the standalone HTML report."""
    line = request.args.get("line", "4")
    if line not in OEE_LINES:
        return jsonify({"error": f"Unknown OEE line: {line}"}), 400

    line_settings = OEE_LINES[line]
    bottleneck_id = line_settings["bottleneck_machine_id"]
    mode = (request.args.get("mode") or "day").strip().lower()
    if mode not in {"day", "week", "month"}:
        return jsonify({"error": "mode must be 'day', 'week', or 'month'"}), 400
    try:
        start_d = datetime.strptime(request.args.get("start_date", ""), "%Y-%m-%d").date()
        end_d = datetime.strptime(request.args.get("end_date", ""), "%Y-%m-%d").date()
    except ValueError:
        return jsonify({"error": "start_date and end_date are required in YYYY-MM-DD format"}), 400
    if end_d < start_d:
        return jsonify({"error": "end_date must be >= start_date"}), 400

    buckets: Dict[date, dict] = {}
    errors: List[dict] = []
    for current_date in _daterange(start_d, end_d):
        period_start, period_end = _period_bounds(current_date, mode)
        # dict.setdefault returns the value of the key (period_start) or inserts
        # key with the default value (second argument) and then returns
        buckets.setdefault(period_start, {
            "start": max(period_start, start_d).isoformat(),
            "end": min(period_end, end_d).isoformat(),
            "bottleneck": {"run": 0.0, "idle": 0.0, "stop": 0.0},
            "machines": {machine_id: 0.0 for machine_id in MACHINES},
            "machine_observed_seconds": {machine_id: 0.0 for machine_id in MACHINES},
        })

    jobs = [(current_date,  machine_id) for current_date in _daterange(start_d, end_d) for machine_id in MACHINES]
    # each machine_day fetch is an independent HTTP request, the thread pool
    # overlaps those waits, up to 12 fetches running at once
    with ThreadPoolExecutor(max_workers=min(12, max(1, len(jobs)))) as executor:
        # each call to executor.submit schedules a fetch and gives you a future
        # a future is a handle to use later to get the results
        futures = {
            # map each future obj to its original input
            # left of the colon is the key (future obj), right is the value of the dict
            executor.submit(_fetch_machine_day, machine_id, current_date.isoformat()): (current_date, machine_id)
            for current_date, machine_id in jobs
        }
        # iterate over futures in completion order
        for future in as_completed(futures):
            current_date, machine_id = futures[future]
            try:
                # future.result is what _fetch_machine_day returns
                totals = _state_totals_from_day(future.result())
            except Exception:
                current_app.logger.exception("Failed to fetch report data for %s on %s", machine_id, current_date)
                errors.append({"machine_id": machine_id, "date": current_date.isoformat(), "error": "Machine day data unavailable"})
                continue
            period_start, _ = _period_bounds(current_date, mode)
            bucket = buckets[period_start]
            observed = totals["run"] + totals["idle"] + totals["stop"]
            bucket["machines"][machine_id] += totals["stop"]
            bucket["machine_observed_seconds"][machine_id] += observed
            if machine_id == bottleneck_id:
                for state in ("run", "idle", "stop"):
                    bucket["bottleneck"][state] += totals[state]
    
    return jsonify({
        "mode": mode, "start_date": start_d.isoformat(), "end_date": end_d.isoformat(),
        "machine_labels": {machine_id: meta["machine_name"] for machine_id, meta in MACHINES.items()},
        "buckets": [buckets[key] for key in sorted(buckets)], "errors": errors,
    })