from __future__ import annotations

from pathlib import Path
from typing import Any, Dict
from sqlalchemy import text

from .config import LOG_FOLDER, MACHINE_ID, SYNC_TABLE
from .log_files import list_board_log_files
from .parser import build_board_dataframe
from .storage import (
    _bootstrap_log_files, _cached_log_segments, 
    _rebuild_runtime, _write_cycles, ensure_tables
)

def run_once(engine, 
             log_folder: str | Path = LOG_FOLDER, 
             force: bool = False, *, verbose: bool = False) -> Dict[str, Any]:
    root = Path(log_folder)
    files = list_board_log_files(root)
    ensure_tables(engine)
    with engine.begin() as conn:
        # Share the existing writer lock and commit the cache with the board and runtime writes.
        conn.execute(text(f"""INSERT INTO `{SYNC_TABLE}` (writer_name,source_file) VALUES ('screw','')
            ON DUPLICATE KEY UPDATE writer_name='screw'"""))
        selected, checkpointed = _bootstrap_log_files(conn, root, files, force=force)
        read_segments, counts = _cached_log_segments(conn, root, force=force)
        boards = build_board_dataframe(root, selected, verbose=verbose, read_segments=read_segments)
        print(f"[CACHE] reused={counts['cached']:,} parsed={counts['parsed']:,} "
              f"checkpointed={checkpointed + counts['checkpointed']:,} "
              f"changed_during_read={counts['changing']:,}", flush=True)
        print(f"[WRITE] Checking {len(boards):,} complete cycles against boardresult.", flush=True)
        changed, runtime_changed = _write_cycles(conn, boards)
        marker = conn.execute(text(f"""SELECT source_file FROM `{SYNC_TABLE}`
            WHERE writer_name='screw'""")).scalar()
        runtime_count = 0
        if runtime_changed or marker == "[runtime_pending]" or force:
            print("[WRITE] Rebuilding runtime intervals.", flush=True)
            runtime_count = _rebuild_runtime(conn)
            marker = "[runtime_pending]" if runtime_count is None else "[cycle_writer]"
            conn.execute(text(f"""UPDATE `{SYNC_TABLE}` SET source_file=:marker,
                processed_at=CURRENT_TIMESTAMP WHERE writer_name='screw'"""), {"marker": marker})
    print(f"[DONE] {MACHINE_ID} board_events_changed={changed} runtime_rows={runtime_count}")
    return {"changed": bool(changed or runtime_count), "files": len(files),
            "runtime_rows": runtime_count, "board_rows": changed}
