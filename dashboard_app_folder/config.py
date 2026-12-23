import json
import os
from datetime import time
from pathlib import Path

config_path = Path(os.environ.get("DASHBOARD_CONFIG",
                                  Path(__file__).with_name("config.json")))
# with automatically closes the file when the block ends, even if the JSON 
# is invalid and parsing raises an error
with config_path.open(encoding="utf-8") as stream:
    settings = json.load(stream)

DASHBOARD_HOST = settings.get("dashboard_host", "0.0.0.0")
DASHBOARD_PORT = settings.get("dashboard_port", "5000")

MACHINES = settings["machines"]
FILE_STATIONS = {**MACHINES, **settings["file_only_stations"]}
OEE_LINES = settings["oee_lines"]
BOTTLENECK_MACHINE_ID = settings["bottleneck_machine_id"]
YIELD_MACHINE_IDS = tuple(settings["yield_machine_ids"])
LINE_STATE_IDS = tuple(settings["line_state_ids"])
CYCLE_TIME_IDS = frozenset(settings["cycle_time_ids"])
IDEAL_BOARDS_PER_RUN_HOUR = float(settings["ideal_boards_per_run_hour"])
SHIFT_BOUNDARIES = tuple(time.fromisoformat(value) for value in settings["shift_boundaries"])
SHIFT_DEDUCTION_SECONDS = float(settings["shift_deduction_seconds"])
CONNECT_TIMEOUT = float(settings.get("connect_timeout", 1.5))
READ_TIMEOUT = float(settings.get("read_timeout", 8.0))
if (len(SHIFT_BOUNDARIES) != 3 or SHIFT_BOUNDARIES[0] != time.min
        or tuple(sorted(set(SHIFT_BOUNDARIES))) != SHIFT_BOUNDARIES):
    raise ValueError("Provide three increasing shift boundaries starting at midnight")
# Except for file-only stations, all other special machines must be in the MACHINES dictionary
if (not YIELD_MACHINE_IDS or not set(LINE_STATE_IDS).issubset(MACHINES)
        or not {BOTTLENECK_MACHINE_ID, *YIELD_MACHINE_IDS}.issubset(LINE_STATE_IDS)
        or not CYCLE_TIME_IDS.issubset(MACHINES)):
    raise ValueError("Check the configured runtime, quality and cycle-time station IDs")
