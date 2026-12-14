from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional, Tuple
from itertools import chain
from sqlalchemy import text
import pandas as pd

from .config import BOARD_TABLE, LOG_FOLDER, OUTPUT_TABLE
from .intervals import StreamingStateBuilder
from .log_files import files_at_or_after_timestamp, list_hourly_log_files
from .parser import iter_event_batches
from .storage import (
    StreamingBoardWriter,
    ensure_boardresult_table,
    ensure_runtime_unique_key,
    ensure_runtimebylog_table,
    ensure_sync_checkpoint_table,
    get_latest_runtime_event_timestamp,
    insert_runtime_batch,
    remove_board_duplicates,
    remove_runtime_duplicates,
    seed_state_builder_from_database,
    set_processed_source_file,
    _sql_records,
)

_LAST_FILE_SNAPSHOT: Optional[Tuple[Tuple[str, int, int], ...]] = None

def sync_vision_events(engine, root: Path, files: List[Path], full_rescan: bool = False) -> int:
    ensure_boardresult_table(engine)
    statement = text(f"""
        INSERT INTO `{BOARD_TABLE}`
            (timestamp, serial_number, action_name, result, source_file,
             board_enter_timestamp, vision_cycle_no)
        VALUES (:timestamp, :serial_number, :action_name, :result, :source_file,
                :board_enter_timestamp, :vision_cycle_no)
        ON DUPLICATE KEY UPDATE id = id
    """)
    # Replay from the latest stored board's entry hour. This rebuilds context
    # even if the prior poll stopped between vision start and vision end.
    count = 0
    parsed = 0
    batches = 0
    target = f"{engine.url.database}.{BOARD_TABLE}"
    with engine.begin() as conn:
        anchor = conn.execute(text(f"""
            SELECT MAX(board_enter_timestamp) FROM `{BOARD_TABLE}`
            WHERE vision_cycle_no IS NOT NULL
        """)).scalar()
        if full_rescan:
            anchor = None
        replay_files = files_at_or_after_timestamp(files, anchor)
        print(f"[BOARD] {target}: scanning {len(replay_files):,} hourly file(s), "
              f"replay anchor={anchor or 'full history'}.", flush=True)

        def write_vision_rows(rows: pd.DataFrame) -> None:
            nonlocal count, parsed, batches
            records = _sql_records(rows, ["timestamp", "board_enter_timestamp"])
            result = conn.execute(statement, records)
            count += result.rowcount
            parsed += len(records)
            batches += 1
            if batches == 1 or batches % 25 == 0:
                print(f"[BOARD] {target}: staged {parsed:,} vision event(s). "
                      "Commit pending.", flush=True)

        for _ in iter_event_batches(root, replay_files, vision_sink=write_vision_rows):
            pass

    with engine.connect() as conn:
        starts, ends, latest = conn.execute(text(f"""
            SELECT COUNT(CASE WHEN action_name = 'vision_start' THEN 1 END),
                   COUNT(CASE WHEN action_name = 'vision_end' THEN 1 END),
                   MAX(timestamp)
            FROM `{BOARD_TABLE}`
            WHERE vision_cycle_no IN (1, 2)
              AND action_name IN ('vision_start', 'vision_end')
        """)).one()
    print(f"[BOARD] {target}: commit complete. Parsed={parsed:,}. "
          f"Verified in table: starts={starts:,}, ends={ends:,}, "
          f"latest={latest or 'none'}.", flush=True)
    if not parsed:
        print("[BOARD] No vision events parsed. Check the log folder and look "
              "for product entry, Get11/Get12, and DnMark1 markers.", flush=True)
    return count

def run_once(engine, log_folder: str | Path = LOG_FOLDER, force: bool = False) -> Dict[str, Any]:
    """Sync new/changed hourly logs into runtimebylog."""
    global _LAST_FILE_SNAPSHOT

    root = Path(log_folder)
    files = list_hourly_log_files(root)
    ensure_runtimebylog_table(engine, OUTPUT_TABLE)
    ensure_sync_checkpoint_table(engine)
    if not files:
        print(f"[BOARD] No hourly log files found under {root.resolve()}; no vision rows written.", flush=True)
        return {"changed": False, "files": 0, "runtime_rows": 0}
    vision_count = sync_vision_events(engine, root, files)
    startup_duplicates = remove_runtime_duplicates(engine, OUTPUT_TABLE)
    ensure_runtime_unique_key(engine, OUTPUT_TABLE)
    if startup_duplicates:
        print(f"[DB CHECK] runtime duplicates removed: {startup_duplicates}")

    latest_timestamp = get_latest_runtime_event_timestamp(engine)
    candidate_files = files_at_or_after_timestamp(files, latest_timestamp)
    if not candidate_files:
        return {"changed": bool(vision_count), "files": len(files), "runtime_rows": 0, "vision_rows_affected": vision_count}
    newest_relative = str(candidate_files[-1].relative_to(root))
    snapshot = ((newest_relative, 0, 0),)
    event_batches = iter_event_batches(root, candidate_files, latest_timestamp)
    first_batch = next(event_batches, None)
    if first_batch is None:
        return {"changed": bool(vision_count), "files": len(files), "runtime_rows": 0, "vision_rows_affected": vision_count}

    builder = StreamingStateBuilder()
    seed_state_builder_from_database(engine, builder)
    runtime_count = 0
    event_count = 0
    for event_batch in [first_batch]:
        event_count += len(event_batch)
        runtime_count += insert_runtime_batch(engine, builder.add_events(event_batch))
        print(f"[STREAM] processed_events={event_count:,} runtime_rows={runtime_count:,}")
    for event_batch in event_batches:
        event_count += len(event_batch)
        runtime_count += insert_runtime_batch(engine, builder.add_events(event_batch))
        print(f"[STREAM] processed_events={event_count:,} runtime_rows={runtime_count:,}")
    runtime_count += insert_runtime_batch(engine, builder.finish())
    final_duplicates = remove_runtime_duplicates(engine, OUTPUT_TABLE)
    if final_duplicates:
        print(f"[DB CHECK] final runtime duplicates removed: {final_duplicates}")
    _LAST_FILE_SNAPSHOT = snapshot
    set_processed_source_file(engine, newest_relative)
    print(
        f"[DONE] log sync files={len(files)} runtimebylog={runtime_count}"
    )
    return {
        "changed": True,
        "files": len(files),
        "runtime_rows": runtime_count,
        "vision_rows_affected": vision_count,
    }