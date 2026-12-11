from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional, Tuple
from itertools import chain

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
)

_LAST_FILE_SNAPSHOT: Optional[Tuple[Tuple[str, int, int], ...]] = None

def run_once(engine, 
             log_folder: str | Path = LOG_FOLDER, 
             force: bool = False) -> Dict[str, Any]:
    """Sync new/changed hourly logs into runtimebylog and boardresult."""
    global _LAST_FILE_SNAPSHOT

    root = Path(log_folder)
    files = list_hourly_log_files(root)
    ensure_runtimebylog_table(engine, OUTPUT_TABLE)
    ensure_boardresult_table(engine, BOARD_TABLE)
    ensure_sync_checkpoint_table(engine)
    if not files:
        return {"changed": False, 
                "files": 0, 
                "runtime_rows": 0, 
                "board_rows": 0}
    startup_runtime_duplicates = remove_runtime_duplicates(engine, OUTPUT_TABLE)
    startup_board_duplicates = remove_board_duplicates(engine, BOARD_TABLE)
    ensure_runtime_unique_key(engine, OUTPUT_TABLE)
    if startup_runtime_duplicates or startup_board_duplicates:
        print(
            "[DB CHECK] startup duplicates removed "
            f"runtime={startup_runtime_duplicates} board={startup_board_duplicates}"
        )

    latest_timestamp = get_latest_runtime_event_timestamp(engine)
    candidate_files = files_at_or_after_timestamp(files, latest_timestamp)
    if not candidate_files:
        return {"changed": False, 
                "files": len(files), 
                "runtime_rows": 0, 
                "board_rows": 0}
    # at the end of the sync will be updated into the sync_state table
    newest_relative = str(candidate_files[-1].relative_to(root))
    snapshot = ((newest_relative, 0, 0),) # file size and modification time placeholder
    event_batches = iter_event_batches(root, candidate_files, latest_timestamp)
    # This is where the yield comes in
    # None is the final return when the iteration is exhausted
    first_batch = next(event_batches, None)
    if first_batch is None:
        return {"changed": False, "files": len(files), "runtime_rows": 0, "board_rows": 0}

    # prep both writer: remove the final row for the state table, and get 
    # the latest sn from board table
    state_builder = StreamingStateBuilder()
    seed_state_builder_from_database(engine, state_builder)
    board_writer = StreamingBoardWriter()
    board_writer.seed_from_database(engine)

    runtime_count = 0
    board_count = 0
    event_count = 0
    # first_batch and event_batches are both iterators, so we can chain them together
    # chain parses each remaining batch when requested, while extend() would 
    # parse all remaining batches at once
    # both batch are dict-like data rows
    for event_batch, board_batch in chain([first_batch], event_batches):
        event_count += len(event_batch)
        runtime_count += insert_runtime_batch(engine, state_builder.add_events(event_batch))
        board_count += board_writer.write(engine, board_batch)
        print(
            f"[STREAM] processed_events={event_count:,} "
            f"runtime_rows={runtime_count:,} board_rows={board_count:,}"
        )
    # finish it up
    runtime_count += insert_runtime_batch(engine, state_builder.finish())
    final_runtime_duplicates = remove_runtime_duplicates(engine, OUTPUT_TABLE)
    final_board_duplicates = remove_board_duplicates(engine, BOARD_TABLE)
    if final_runtime_duplicates or final_board_duplicates:
        print(
            "[DB CHECK] final duplicates removed "
            f"runtime={final_runtime_duplicates} board={final_board_duplicates}"
        )
    _LAST_FILE_SNAPSHOT = snapshot
    set_processed_source_file(engine, newest_relative)
    print(
        f"[DONE] log sync files={len(files)} runtimebylog={runtime_count} "
        f"boardresult={board_count}"
    )
    return {
        "changed": True,
        "files": len(files),
        "runtime_rows": runtime_count,
        "board_rows": board_count,
    }