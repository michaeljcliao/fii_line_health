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

MACHINE_ID = settings.get("machine_id", "screw1")
LOG_FOLDER = Path(settings["log_folder"])
LOG_FILENAME = settings.get("log_filename", "Log-EN.txt")
EXPORT_CSV_PATH = LOG_FOLDER / settings.get("export_csv_path", "runtimebylog.csv")
FINAL_END_MINUTES = settings.get("final_end_minutes", 10)
OUTPUT_TABLE = settings.get("output_table", "runtimebylog")
BOARD_TABLE = settings.get("board_table", "boardresult")
SYNC_TABLE = settings.get("sync_table", "runtimebylog_sync_state")
FILE_CACHE_TABLE = settings.get("file_cache_table", "runtimebylog_screw_file_cache")
FILE_CACHE_VERSION = settings.get("file_cache_version", 1)
WAIT_IDLE_SECONDS = settings.get("wait_idle_seconds", 100.0)
DB_BATCH_SIZE = settings.get("db_batch_size", 1000)

mysql = settings["mysql"]
MYSQL_HOST = mysql.get("host", "127.0.0.1")
MYSQL_PORT = int(mysql.get("port", 3306))
MYSQL_USER = mysql["user"]
COBOT_MYSQL_PASSWORD = mysql["password"]
MYSQL_DB = mysql["database"]

TIME_RE = re.compile(r"^(?P<time>\d{2}:\d{2}:\d{2});(?P<message>.*)$")
DATE_FOLDER_RE = re.compile(r"^(?P<date>\d{4}-\d{2}-\d{2})$")
BAD_RE = re.compile(r"(?i)(?<![A-Za-z0-9])(?:NG|fail(?:ed|ure)?)(?![A-Za-z0-9])")