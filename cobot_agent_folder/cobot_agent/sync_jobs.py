from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]

if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import threading
import traceback
from datetime import datetime

from .config import (
    DEBUG_STATE,
    MYSQL_DB,
    MYSQL_HOST,
    MYSQL_PASSWORD,
    MYSQL_PORT,
    MYSQL_USER,
    RUNTIME_LOG_INTERVAL_SECONDS,
    SYNC_INTERVAL_SECONDS,
    THIS_MACHINE_ID,
)
from .db import get_engine

"""
starts two background jobs for the cobot agent and lets the API trigger adjusted-runtime sync on demand
"""

_adjust_lock = threading.Lock()
_start_lock = threading.Lock()
# _running indicates that an adjusted sync has been claimed and 
# is about to run or is already running
_running = False
_started = False # records whether both background threads have been launched
_last = {"ok": None, "ts": None, "detail": None} # the last finished adjusted sync’s success flag

def _claim_adjusted_sync():
    global _running
    # check and set under the same lock keeps two callers from both claiming the same job
    with _adjust_lock:
        last = dict(_last)
        if _running:
            # another caller has already claimed the job
            return False, last
        _running = True
        return True, last

def _run_adjusted_job(success_detail):
    global _running
    status = {}
    try:
        from .adjust_runtime_sync import run_once
        
        run_once(
            this_machine_id=THIS_MACHINE_ID,
            mysql_host=MYSQL_HOST,
            mysql_port=MYSQL_PORT,
            mysql_user=MYSQL_USER,
            mysql_password=MYSQL_PASSWORD,
            mysql_db=MYSQL_DB,
            engine=get_engine(),
        )
        status = {"ok": True, "detail": success_detail}
    except Exception as exc:
        status = {"ok": False, "detail": repr(exc)}
        if DEBUG_STATE:
            traceback.print_exc()
    finally:
        with _adjust_lock:
            if status:
                # since _last is a globally defined mutable dictionary
                # the update() persists
                _last.update(status, ts=datetime.now().isoformat(timespec="seconds"))
            _running = False # Done running

# the manual path
def request_adjusted_sync():
    global _running
    claimed, last = _claim_adjusted_sync()
    if not claimed: # another caller has already claimed the job and is running it
        return {"ok": True, "status": "already_running", "last": last}

    # endpoint uses threading.Thread so it can return "started" immediately
    # while _run_adjusted_job() does the MySQL work in the background
    try:
        # Thread.start() launches the thread and lets the calling code 
        # continue without waiting for the job to finish
        threading.Thread(target=_run_adjusted_job, 
                         args=("run_once completed",), # the success message
                         # daemon=True makes sure if agent exit, the job terminates
                         daemon=True).start() 
    except RuntimeError:
        with _adjust_lock:
            _running = False
        raise
    return {"ok": True, "status": "started", "last": last}

# the scheduled path
def _sync_loop():
    wait = threading.Event() # pause the thread for a period of time
    while True: # repeats the loop as long as the worker is running
        claimed, _ = _claim_adjusted_sync()
        # if the worker successfully reserves it, run it
        if claimed:
            _run_adjusted_job("background sync completed")
        # Since nothing set() the event, the wait ends when timeout expires
        wait.wait(SYNC_INTERVAL_SECONDS)

def _runtime_log_loop():
    wait = threading.Event() # pause the thread for a period of time
    while True:
        try:
            from cobot_runtime_writer_folder.runtimebylog_writer_cobot import run_once
            
            result = run_once(engine=get_engine())
            if result.get("changed"):
                print(f"[RUNTIME LOG] incremental sync: {result}", flush=True)
        except Exception as exc:
            print(f"[RUNTIME LOG] sync failed: {exc!r}", flush=True)
            if DEBUG_STATE:
                traceback.print_exc()
        wait.wait(RUNTIME_LOG_INTERVAL_SECONDS)

def start_sync_workers():
    global _started
    with _start_lock:
        if _started:
            return
        # Check the existing writer dependencies before starting either loop.
        from .adjust_runtime_sync import run_once as adjusted_run_once
        from cobot_runtime_writer_folder.runtimebylog_writer_cobot import run_once as runtimebylog_run_once
        from .routes.shadow import _shadow_daily_loop

        if not callable(adjusted_run_once) or not callable(runtimebylog_run_once):
            raise TypeError("Both writer modules must expose a callable run_once")
        if not callable(_shadow_daily_loop):
            raise TypeError("The shadow scheduler must be callable")
        threading.Thread(target=_sync_loop, daemon=True).start()
        threading.Thread(target=_runtime_log_loop, daemon=True).start()
        threading.Thread(target=_shadow_daily_loop, daemon=True).start()
        _started = True