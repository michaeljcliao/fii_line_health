from __future__ import annotations

import os
from functools import lru_cache
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd
from sqlalchemy import URL, create_engine, text, inspect
from sqlalchemy.dialects.mysql import DATETIME, DOUBLE, VARCHAR

from .config import (
    BOARD_TABLE,
    DB_BATCH_SIZE,
    MYSQL_DB,
    MYSQL_HOST,
    MYSQL_PORT,
    MYSQL_USER,
    COBOT_MYSQL_PASSWORD,
    OUTPUT_TABLE,
)
from .intervals import StreamingStateBuilder

@lru_cache(maxsize=1)
def get_engine():
    url = URL.create(
        "mysql+pymysql", username=MYSQL_USER,
        password=COBOT_MYSQL_PASSWORD, host=MYSQL_HOST,
        port=MYSQL_PORT, database=MYSQL_DB,
    )
    return create_engine(url, pool_pre_ping=True)

def ensure_runtimebylog_table(engine, table_name: str = OUTPUT_TABLE) -> None:
    ddl = f"""
    CREATE TABLE IF NOT EXISTS `{table_name}` (
      `id` BIGINT NOT NULL AUTO_INCREMENT,
      `start_ts` DATETIME NOT NULL,
      `end_ts` DATETIME NOT NULL,
      `state` VARCHAR(16) NOT NULL,
      `duration_sec` DOUBLE NOT NULL,
      `duration_min` DOUBLE NOT NULL,
      `start_action` VARCHAR(64) NULL,
      `end_action` VARCHAR(64) NULL,
      PRIMARY KEY (`id`),
      INDEX `idx_start_ts` (`start_ts`),
      INDEX `idx_state` (`state`)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
    """
    with engine.begin() as conn:
        conn.execute(text(ddl))

def ensure_boardresult_table(engine) -> None:
    with engine.begin() as conn:
        conn.execute(text(f"""
            CREATE TABLE IF NOT EXISTS `{BOARD_TABLE}` (
                id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
                timestamp DATETIME NOT NULL,
                serial_number VARCHAR(255) NULL,
                action_name VARCHAR(64) NOT NULL,
                result VARCHAR(32) NULL,
                source_file VARCHAR(1024) NOT NULL,
                board_enter_timestamp DATETIME NULL,
                vision_cycle_no TINYINT UNSIGNED NULL,
                UNIQUE KEY uq_hs_vision_event
                    (board_enter_timestamp, vision_cycle_no, action_name, timestamp)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        """))
        columns = {column["name"] for column in inspect(conn).get_columns(BOARD_TABLE)}
        for column, sql_type in (
            ("board_enter_timestamp", "DATETIME"),
            ("vision_cycle_no", "TINYINT UNSIGNED"),
        ):
            if column not in columns:
                conn.execute(text(f"ALTER TABLE `{BOARD_TABLE}` ADD COLUMN {column} {sql_type} NULL"))
        indexes = {index["name"] for index in inspect(conn).get_indexes(BOARD_TABLE)}
        if "uq_hs_vision_event" not in indexes:
            conn.execute(text(f"""
                ALTER TABLE `{BOARD_TABLE}` ADD UNIQUE KEY uq_hs_vision_event
                    (board_enter_timestamp, vision_cycle_no, action_name, timestamp)
            """))

def remove_runtime_duplicates(engine, table_name: str = OUTPUT_TABLE) -> int:
    sql = text(f"""
        DELETE duplicate_row
        FROM `{table_name}` duplicate_row
        INNER JOIN `{table_name}` keep_row
          ON duplicate_row.start_ts = keep_row.start_ts
         AND duplicate_row.end_ts = keep_row.end_ts
         AND duplicate_row.state = keep_row.state
         AND duplicate_row.id > keep_row.id
    """)
    with engine.begin() as conn:
        result = conn.execute(sql)
        return max(0, int(result.rowcount or 0))


# def remove_board_duplicates(engine, table_name: str = BOARD_TABLE) -> int:
#     sql = text(f"""
#         DELETE duplicate_row
#         FROM `{table_name}` duplicate_row
#         INNER JOIN `{table_name}` keep_row
#           ON duplicate_row.timestamp = keep_row.timestamp
#          AND duplicate_row.serial_number <=> keep_row.serial_number
#          AND duplicate_row.action_name = keep_row.action_name
#          AND duplicate_row.result <=> keep_row.result
#          AND duplicate_row.source_file = keep_row.source_file
#          AND duplicate_row.id > keep_row.id
#     """)
#     with engine.begin() as conn:
#         result = conn.execute(sql)
#         return max(0, int(result.rowcount or 0))

def ensure_runtime_unique_key(engine, table_name: str = OUTPUT_TABLE) -> None:
    check = text("""
        SELECT 1
        FROM information_schema.statistics
        WHERE table_schema = DATABASE()
            AND table_name = :table_name
            AND index_name = 'uq_runtimebylog_interval'
        LIMIT 1
    """)
    with engine.begin() as conn:
        # first() is not None that means there is that single row
        exists = conn.execute(check, {"table_name": table_name}).first() is not None
        # this establishing of unique key can be performed at the building of 
        # the table even with zero rows
        if not exists:
            conn.execute(text(f"""
                ALTER TABLE `{table_name}`
                ADD UNIQUE KEY `uq_runtimebylog_interval` (`start_ts`, `end_ts`, `state`)
            """))
def ensure_sync_checkpoint_table(engine) -> None:
    with engine.begin() as conn:
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS `runtimebylog_sync_state` (
              `writer_name` VARCHAR(64) NOT NULL,
              `source_file` VARCHAR(1024) NOT NULL,
              `processed_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
                ON UPDATE CURRENT_TIMESTAMP,
              PRIMARY KEY (`writer_name`)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        """))


def get_processed_source_file(engine) -> Optional[str]:
    with engine.connect() as conn:
        row = conn.execute(text("""
            SELECT source_file FROM runtimebylog_sync_state
            WHERE writer_name = 'hs' LIMIT 1
        """)).first()
    return str(row[0]) if row else None

def set_processed_source_file(engine, source_file: str) -> None:
    with engine.begin() as conn:
        # ON DUPLICATE KEY UPDATE means if there were already rows, then update
        conn.execute(text("""
            INSERT INTO runtimebylog_sync_state (writer_name, source_file)
            VALUES ('hs', :source_file)
            ON DUPLICATE KEY UPDATE
              source_file=VALUES(source_file), processed_at=CURRENT_TIMESTAMP
        """), {"source_file": source_file})

def _sql_records(df: pd.DataFrame, datetime_columns: List[str]) -> List[Dict[str, Any]]:
    out = df.astype(object).where(pd.notna(df), None)
    for column in datetime_columns:
        if column in df.columns:
            values = pd.to_datetime(df[column])
            out[column] = pd.Series(
                [None if pd.isna(value) else value.to_pydatetime() for value in values],
                index=df.index,
                dtype=object,
            )
    return out.to_dict("records")

def replace_runtime_table(
    engine,
    df_intervals: pd.DataFrame,
    runtime_table: str = OUTPUT_TABLE,
) -> int:
    """Replace runtimebylog and commit each processed batch."""
    ensure_runtimebylog_table(engine, runtime_table)
    removed_before = remove_runtime_duplicates(engine, runtime_table)
    ensure_runtime_unique_key(engine, runtime_table)

    runtime_cols = [
        "start_ts", "end_ts", "state", "duration_sec", "duration_min",
        "start_action", "end_action",
    ]
    runtime_rows = _sql_records(df_intervals.reindex(columns=runtime_cols), ["start_ts", "end_ts"])

    runtime_insert = text(f"""
        INSERT INTO `{runtime_table}`
          (`start_ts`, `end_ts`, `state`, `duration_sec`, `duration_min`, `start_action`, `end_action`)
        VALUES
          (:start_ts, :end_ts, :state, :duration_sec, :duration_min, :start_action, :end_action)
        ON DUPLICATE KEY UPDATE
          duration_sec = VALUES(duration_sec),
          duration_min = VALUES(duration_min),
          start_action = VALUES(start_action),
          end_action = VALUES(end_action)
    """)
    with engine.begin() as conn:
        conn.execute(text(f"DELETE FROM `{runtime_table}`"))

    for i in range(0, len(runtime_rows), DB_BATCH_SIZE):
        with engine.begin() as conn:
            conn.execute(runtime_insert, runtime_rows[i:i + DB_BATCH_SIZE])

    removed_after = remove_runtime_duplicates(engine, runtime_table)
    if removed_before or removed_after:
        print(f"[DB CHECK] runtime duplicates removed: before={removed_before} after={removed_after}")

    return len(runtime_rows)

# def replace_derived_tables(
#     engine,
#     df_intervals: pd.DataFrame,
#     df_boards: pd.DataFrame,
#     runtime_table: str = OUTPUT_TABLE,
#     board_table: str = BOARD_TABLE,
# ) -> Tuple[int, int]:
#     """Replace both tables and commit each processed batch."""
#     ensure_runtimebylog_table(engine, runtime_table)
#     ensure_boardresult_table(engine, board_table)
#     runtime_removed_before = remove_runtime_duplicates(engine, runtime_table)
#     board_removed_before = remove_board_duplicates(engine, board_table)
#     ensure_runtime_unique_key(engine, runtime_table)

#     runtime_cols = [
#         "start_ts", "end_ts", "state", "duration_sec", "duration_min",
#         "start_action", "end_action",
#     ]
#     board_cols = ["timestamp", "serial_number", "action_name", "result", "source_file"]
#     runtime_rows = _sql_records(df_intervals.reindex(columns=runtime_cols), ["start_ts", "end_ts"])
#     board_rows = _sql_records(df_boards.reindex(columns=board_cols), ["timestamp"])

#     # the runtime row if already exist is treated as one that can be refreshed
#     runtime_insert = text(f"""
#         INSERT INTO `{runtime_table}`
#             (`start_ts`, `end_ts`, `state`, `duration_sec`, `duration_min`, `start_action`, `end_action`)
#         VALUES
#             (:start_ts, :end_ts, :state, :duration_sec, :duration_min, :start_action, :end_action)
#         ON DUPLICATE KEY UPDATE
#             duration_sec = VALUES(duration_sec),
#             duration_min = VALUES(duration_min),
#             start_action = VALUES(start_action),
#             end_action = VALUES(end_action)
#     """)
#     # the board row if already exists is deemed the same log seen again, so skip
#     # SELECT... build the candidate row
#     # FROM DUAL is a dummy table: optional here
#     board_insert = text(f"""
#         INSERT INTO `{board_table}`
#             (`timestamp`, `serial_number`, `action_name`, `result`, `source_file`)
#         SELECT :timestamp, :serial_number, :action_name, :result, :source_file
#         FROM DUAL
#         WHERE NOT EXISTS (
#             SELECT 1 FROM `{board_table}` existing
#             WHERE existing.timestamp = :timestamp
#                 AND existing.serial_number <=> :serial_number
#                 AND existing.action_name = :action_name
#                 AND existing.result <=> :result
#                 AND existing.source_file = :source_file
#         )
#     """)

#     # Complete re-parse, hence the deletion
#     with engine.begin() as conn:
#         conn.execute(text(f"DELETE FROM `{runtime_table}`"))
#         conn.execute(text(f"DELETE FROM `{board_table}`"))
    
#     # each insert is size DB_BATCH_SIZE
#     for i in range(0, len(runtime_rows), DB_BATCH_SIZE):
#         with engine.begin() as conn:
#             conn.execute(runtime_insert, runtime_rows[i:i + DB_BATCH_SIZE])

#     for i in range(0, len(board_rows), DB_BATCH_SIZE):
#         with engine.begin() as conn:
#             conn.execute(board_insert, board_rows[i:i + DB_BATCH_SIZE])

#     runtime_removed_after = remove_runtime_duplicates(engine, runtime_table)
#     board_removed_after = remove_board_duplicates(engine, board_table)
#     if any((runtime_removed_before, board_removed_before, runtime_removed_after, board_removed_after)):
#         print(
#             "[DB CHECK] duplicates removed "
#             f"runtime(before={runtime_removed_before}, after={runtime_removed_after}) "
#             f"board(before={board_removed_before}, after={board_removed_after})"
#         )

#     return len(runtime_rows), len(board_rows)

def seed_state_builder_from_database(engine, 
                                     builder: StreamingStateBuilder,
                                     # OUTPUT_TABLE is runtimebylog 
                                     table_name: str = OUTPUT_TABLE) -> None:
    """Continue from the last stored event and remove its temporary tail."""
    # Look at the latest end_ts row
    sql = text(f"""
        SELECT id, start_ts, end_ts, state, start_action, end_action
        FROM `{table_name}` ORDER BY end_ts DESC, id DESC LIMIT 1
    """)
    with engine.begin() as conn:
        # mappings() expose each row as a dict-like mapping
        row = conn.execute(sql).mappings().first()
        if row is None:
            return
        if row["end_action"] == "__END__":
            # last real event is at the start_ts with the start_action
            builder.previous = {
                "timestamp": pd.Timestamp(row["start_ts"]),
                "action_name": row["start_action"],
            }
            conn.execute(text(f"DELETE FROM `{table_name}` WHERE id = :id"), {"id": row["id"]})
        else:
            # a meaningful last event, at end_ts with the end_action
            builder.previous = {
                "timestamp": pd.Timestamp(row["end_ts"]),
                "action_name": row["end_action"],
            }
        builder.mode = str(row["state"] or "RUN").upper()

def get_latest_runtime_event_timestamp(engine, 
                                       table_name: str = OUTPUT_TABLE) -> Optional[pd.Timestamp]:
    """Return the last real event time, not the end of the temporary tail."""
    sql = text(f"""
        SELECT start_ts, end_ts, end_action
        FROM `{table_name}` ORDER BY end_ts DESC, id DESC LIMIT 1
    """)
    with engine.connect() as conn:
        row = conn.execute(sql).mappings().first()
    if row is None:
        return None
    value = row["start_ts"] if row["end_action"] == "__END__" else row["end_ts"]
    return pd.Timestamp(value)

def insert_runtime_batch(engine, df_intervals: pd.DataFrame, table_name: str = OUTPUT_TABLE) -> int:
    if df_intervals.empty:
        return 0
    rows = _sql_records(df_intervals, ["start_ts", "end_ts"])
    sql = text(f"""
        INSERT INTO `{table_name}`
          (`start_ts`, `end_ts`, `state`, `duration_sec`, `duration_min`, `start_action`, `end_action`)
        VALUES
          (:start_ts, :end_ts, :state, :duration_sec, :duration_min, :start_action, :end_action)
        ON DUPLICATE KEY UPDATE
          duration_sec=VALUES(duration_sec), duration_min=VALUES(duration_min),
          start_action=VALUES(start_action), end_action=VALUES(end_action)
    """)
    with engine.begin() as conn:
        conn.execute(sql, rows)
    return len(rows)

# class StreamingBoardWriter:
#     def __init__(self):
#         self.last_serial: Optional[str] = None

#     def seed_from_database(self, engine, table_name: str = BOARD_TABLE) -> None:
#         sql = text(f"""
#             SELECT serial_number FROM `{table_name}`
#             WHERE serial_number IS NOT NULL AND serial_number <> ''
#             ORDER BY timestamp DESC, id DESC LIMIT 1
#         """)
#         with engine.connect() as conn:
#             row = conn.execute(sql).first()
#         # get the latest serial number in the boardresult table
#         if row is not None:
#             self.last_serial = str(row[0])

#     def write(self, engine, 
#               board_events: List[Dict[str, Any]], 
#               table_name: str = BOARD_TABLE) -> int:
#         if not board_events:
#             return 0
#         rows = []
#         for record in sorted(board_events, key=lambda r: pd.Timestamp(r["timestamp"])):
#             # prepares a board record for insertion into MySQL
#             row = dict(record)
#             serial = row.get("serial_number")
#             if serial is not None and not pd.isna(serial) and str(serial).strip():
#                 self.last_serial = str(serial)
#             else:
#                 # if no usable serial number, the cell is filled with last_serial
#                 row["serial_number"] = self.last_serial
#             row["timestamp"] = pd.Timestamp(row["timestamp"]).to_pydatetime()
#             for key, value in list(row.items()):
#                 # Convert all to None
#                 if pd.isna(value):
#                     row[key] = None
#             rows.append(row)
#         sql = text(f"""
#             INSERT INTO `{table_name}`
#                 (`timestamp`, `serial_number`, `action_name`, `result`, `source_file`)
#             SELECT :timestamp, :serial_number, :action_name, :result, :source_file FROM DUAL
#             WHERE NOT EXISTS (
#                 SELECT 1 FROM `{table_name}` existing
#                 WHERE existing.timestamp=:timestamp
#                 AND existing.serial_number <=> :serial_number
#                 AND existing.action_name=:action_name
#                 AND existing.result <=> :result
#                 AND existing.source_file=:source_file
#             )
#         """)
#         for index in range(0, len(rows), DB_BATCH_SIZE):
#             with engine.begin() as conn:
#                 conn.execute(sql, rows[index:index + DB_BATCH_SIZE])
#         return len(rows)

# def append_runtimebylog() is outdated