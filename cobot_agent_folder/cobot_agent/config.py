from __future__ import annotations

import json
import os
import re
from pathlib import Path

CONFIG_PATH = Path(
    os.environ.get("COBOT_CONFIG", 
                   Path(__file__).with_name("config.json"))).resolve()
with CONFIG_PATH.open(encoding="utf-8") as config_file:
    settings = json.load(config_file)

THIS_MACHINE_ID = settings["machine_id"]
THIS_MACHINE_NAME = settings.get("machine_name", THIS_MACHINE_ID)

mysql = settings["mysql"]
MYSQL_HOST = mysql.get("host", "127.0.0.1")
MYSQL_PORT = int(mysql.get("port", 3306))
MYSQL_USER = mysql["user"]
MYSQL_PASSWORD = mysql["password"]
MYSQL_DB = mysql["database"]

TABLE_NAME_BASE = settings.get("runtime_table", "adjustedruntimeandyield")
ERROR_TABLE_BASE = settings.get("error_table", "errorcode")
for table in (TABLE_NAME_BASE, ERROR_TABLE_BASE):
    if not re.fullmatch(r"[A-Za-z0-9_]+", table):
        raise ValueError("Table names must contain only letters, digits and underscores")

MAX_ROWS = 50000
ERROR_MAX_ROWS = 200000
ERROR_TOP_K = 6
DEBUG_STATE = settings.get("debug_state", False)
UPLOAD_DIR = (CONFIG_PATH.parent / settings["upload_dir"]).resolve()
EXPORT_DIR = (CONFIG_PATH.parent / settings["export_dir"]).resolve()
SYNC_INTERVAL_SECONDS = int(settings.get("adjusted_sync_interval", 20))
RUNTIME_LOG_INTERVAL_SECONDS = int(settings.get("runtime_log_interval", 300))
RUNTIME_LOG_BOARD_RES_LIMIT = int(settings.get("runtime_log_board_res_limit", 250000))
if min(SYNC_INTERVAL_SECONDS, RUNTIME_LOG_INTERVAL_SECONDS) <= 0:
    raise ValueError("Sync intervals must be positive")

# cycle_time.py
CYCLE_LIVE_SAMPLE = settings.get("num_cycle_live_sample", 50)
CYCLE_LIVE_EVENT_LIMIT = settings.get("cycle_live_event_limit", 2000)
CYCLE_HIST_EVENT_LIMIT = settings.get("cycle_hist_event_limit", 200000)
CYCLE_CACHE_LIMIT = settings.get("cycle_cache_limit", 200)

HTTP_HOST = settings.get("http_host", "0.0.0.0")
HTTP_PORT = int(settings.get("http_port", 7001))
START_SYNC_WORKERS = settings.get("start_sync_workers", True)

hs_settings = settings["hs"]
HS_PHOTO_ROOT = Path(hs_settings["hs_photo_root"]) # Path(r"D:\IAG_Application_Logs\Images\newHS-20261124")
HS_SHADOW_MODEL = hs_settings.get("hs_shadow_model", "trained_model.joblib")
HS_SHADOW_OUTPUT = (CONFIG_PATH.parent / hs_settings["hs_shadow_output_folder"]).resolve()
HS_SHADOW_HOUR = hs_settings.get("hs_shadow_hour", 8)  # local machine time
SHADOW_IMAGE_EXT = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff"}


def prepare_file_directories():
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
