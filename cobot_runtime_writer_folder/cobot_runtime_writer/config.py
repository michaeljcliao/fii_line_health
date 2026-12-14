from __future__ import annotations

import json
import os
from pathlib import Path

CONFIG_PATH = Path(
    os.environ.get("COBOT_CONFIG", 
                   Path(__file__).with_name("config.json"))).resolve()
with CONFIG_PATH.open(encoding="utf-8") as config_file:
    settings = json.load(config_file)

LOG_FOLDER = Path(settings["log_folder"])
EXPORT_CSV_PATH = LOG_FOLDER / settings.get("export_csv_path", "runtimebylog.csv")
FINAL_END_MINUTES = settings.get("final_end_minutes", 10)
OUTPUT_TABLE = settings.get("output_table", "runtimebylog")
BOARD_TABLE = settings.get("board_table", "boardresult")
DB_BATCH_SIZE = settings.get("db_batch_size", 1000)
VISION_COLUMNS = [
    "timestamp", "serial_number", "action_name", "result", "source_file",
    "board_enter_timestamp", "vision_cycle_no",
]

mysql = settings["mysql"]
MYSQL_HOST = mysql.get("host", "127.0.0.1")
MYSQL_PORT = int(mysql.get("port", 3306))
MYSQL_USER = mysql["user"]
COBOT_MYSQL_PASSWORD = mysql["password"]
MYSQL_DB = mysql["database"]
