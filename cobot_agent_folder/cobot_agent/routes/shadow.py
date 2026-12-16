from __future__ import annotations

from datetime import date, datetime, timedelta
from flask import Blueprint, current_app, jsonify, request
import time
import threading
import json
import traceback
from typing import Any, Dict, List, Optional, Tuple

from ..config import (
    THIS_MACHINE_ID, HS_PHOTO_ROOT, HS_SHADOW_MODEL, 
    HS_SHADOW_OUTPUT, HS_SHADOW_HOUR, SHADOW_IMAGE_EXT
)
from ..shadow_heatsink_daily import run_daily_folder

bp = Blueprint("shadow", __name__)

_SHADOW_LOCK = threading.Lock()
# _SHADOW_LOOP_STARTED = False
_SHADOW_LAST: Dict[str, Any] = {"status": "not_started", "date": None, "detail": None}


def _shadow_backfill_once(today=None):
    """Process all unfinished, available photo dates in the prior seven days.

    Oldest first. Missing/no-production days are skipped (not marked complete).
    Each date is independent, so failure does not prevent later dates running.
    Completed dates have a successful daily_summary.json marker.
    """
    today = today or datetime.now().date()
    if not _SHADOW_LOCK.acquire(blocking=False):
        return
    try:
        for days_back in range(7, 0, -1):
            day = today - timedelta(days=days_back)
            date_text = day.isoformat()
            date_text = date_text.replace("-", "_")
            source = HS_PHOTO_ROOT / date_text
            images_dir = source / "OriginalImages" / "DnCheck1" / "OK"
            output = HS_SHADOW_OUTPUT / date_text
            summary_path = output / "daily_summary.json"

            # Only a successful report counts as complete. Corrupt/failed markers retry.
            if summary_path.is_file():
                try:
                    summary = json.loads(
                        summary_path.read_text(encoding="utf-8")
                    )

                    if summary.get("status") == "success":
                        print(
                            f"[SHADOW] {date_text}: already completed",
                            flush=True,
                        )
                        continue

                except (OSError, ValueError):
                    pass

            if not images_dir.is_dir():
                print(
                    f"[SHADOW] {date_text}: directory not found: {images_dir}",
                    flush=True,
                )
                continue

            if not any(
                f.is_file() and f.suffix.lower() in SHADOW_IMAGE_EXT
                for f in images_dir.rglob("*")
            ):
                print(
                    f"[SHADOW] {date_text}: no supported images found",
                    flush=True,
                )
                continue

            try:
                _SHADOW_LAST.update({"status": "running", "date": date_text, "detail": str(source)})
                print(f"[SHADOW] backfill starting {date_text}, source={source}", flush=True)
                summary = run_daily_folder(source, output, model=HS_SHADOW_MODEL)
                _SHADOW_LAST.update({"status": "success", "date": date_text, "detail": summary})
                print(f"[SHADOW] completed {date_text}: "
                      f"{summary['flagged_for_review']} flagged / {summary['total_scored']} scored", flush=True)
            except Exception as exc:
                _SHADOW_LAST.update({"status": "failed", "date": date_text, "detail": repr(exc)})
                print(f"[SHADOW] failed {date_text}: {exc!r}", flush=True)
                traceback.print_exc()
    finally:
        _SHADOW_LOCK.release()


def _shadow_daily_loop():
    """Run one seven-day backfill per day at the configured local hour."""
    if not 0 <= HS_SHADOW_HOUR <= 23:
        print(
            f"[SHADOW] invalid HS_SHADOW_HOUR={HS_SHADOW_HOUR}",
            flush=True,
        )
        return

    print(
        f"[SHADOW] Scheduler started; "
        f"daily run at {HS_SHADOW_HOUR:02d}:00",
        flush=True,
    )

    last_attempt_date = None

    while True:
        now = datetime.now()
        scheduled = datetime.combine(
            now.date(), time(HS_SHADOW_HOUR)
        )

        if now >= scheduled and last_attempt_date != now.date():
            last_attempt_date = now.date()

            try:
                print(
                    f"[SHADOW] Checking seven-day backfill at {now}",
                    flush=True,
                )
                _shadow_backfill_once(today=now.date())

            except Exception as exc:
                print(f"[SHADOW] scheduler error: {exc!r}", flush=True)
                traceback.print_exc()

        now = datetime.now()
        next_run = datetime.combine(
            now.date(), time(HS_SHADOW_HOUR)
        )

        if next_run <= now or last_attempt_date == now.date():
            next_run += timedelta(days=1)

        print(
            f"[SHADOW] Next scheduled run: {next_run}",
            flush=True,
        )

        threading.Event().wait(
            max(0, (next_run - now).total_seconds())
        )

@bp.get("/api/shadow/hs/status")
def api_shadow_status():
    """Read-only status; no unauthenticated remote trigger."""
    yesterday = (datetime.now() - timedelta(days=1)).date().isoformat()
    summary_path = HS_SHADOW_OUTPUT / yesterday / "daily_summary.json"
    summary = None
    if summary_path.is_file():
        try:
            summary = json.loads(summary_path.read_text(encoding="utf-8"))
        except Exception:
            current_app.logger.exception("Could not read shadow summary")
    return jsonify({"machine_id": THIS_MACHINE_ID, "last_run": _SHADOW_LAST,
                    "yesterday": yesterday, "yesterday_report": summary})
