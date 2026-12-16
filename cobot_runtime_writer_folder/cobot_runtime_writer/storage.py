from __future__ import annotations

import json
import os
import zlib
from datetime import datetime, timedelta
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from typing import Any, Dict, List
import pandas as pd

from sqlalchemy import URL, create_engine, text
from sqlalchemy.dialects.mysql import DATETIME, DOUBLE, VARCHAR
from sqlalchemy.exc import DBAPIError

from .config import (
    MACHINE_ID,
    BOARD_TABLE,
    DB_BATCH_SIZE,
    MYSQL_DB,
    MYSQL_HOST,
    MYSQL_PORT,
    MYSQL_USER,
    COBOT_MYSQL_PASSWORD,
    OUTPUT_TABLE,
    SYNC_TABLE,
    FILE_CACHE_TABLE,
    FILE_CACHE_VERSION
)
from .log_files import _date_from_folder
from .parser import parse_board_log
from .intervals import build_runtime_intervals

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

def ensure_boardresult_table(engine, table_name: str = BOARD_TABLE) -> None:
    ddl = f"""
    CREATE TABLE IF NOT EXISTS `{table_name}` (
      `id` BIGINT NOT NULL AUTO_INCREMENT,
      `timestamp` DATETIME NOT NULL,
      `serial_number` VARCHAR(255) NULL,
      `action_name` VARCHAR(64) NOT NULL,
      `result` VARCHAR(32) NULL,
      `source_file` VARCHAR(1024) NOT NULL,
      `cycle_start_ts` DATETIME NULL,
      PRIMARY KEY (`id`),
      INDEX `idx_board_timestamp` (`timestamp`),
      INDEX `idx_board_serial_number` (`serial_number`)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
    """
    with engine.begin() as conn:
        conn.execute(text(ddl))

        column = conn.execute(text(f"""
            SHOW COLUMNS FROM `{table_name}`
            WHERE Field = 'cycle_start_ts'
        """)).first()

        if column is None:
            try:
                conn.execute(text(f"""
                    ALTER TABLE `{table_name}`
                    ADD COLUMN `cycle_start_ts` DATETIME NULL
                """))
            except DBAPIError as exc:
                # The agent and standalone writer can try to add it together.
                if not exc.orig.args or exc.orig.args[0] != 1060:
                    raise

def ensure_tables(engine) -> None:
    ensure_runtimebylog_table(engine)
    ensure_boardresult_table(engine)

    with engine.begin() as conn:
        conn.execute(text(f"""CREATE TABLE IF NOT EXISTS `{SYNC_TABLE}` (
          `writer_name` VARCHAR(64) NOT NULL, `source_file` VARCHAR(1024) NOT NULL,
          `processed_at` TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
          PRIMARY KEY (`writer_name`)) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4"""))

        conn.execute(text(f"""CREATE TABLE IF NOT EXISTS `{FILE_CACHE_TABLE}` (
          file_key BINARY(32) NOT NULL PRIMARY KEY, source_file VARCHAR(1024) NOT NULL,
          size_bytes BIGINT UNSIGNED NOT NULL, mtime_ns BIGINT NOT NULL,
          parser_version INT NOT NULL, payload LONGBLOB NOT NULL
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4"""))

def _insert_runtime(conn, rows: List[Dict[str, Any]]) -> int:
    from sqlalchemy import text

    if not rows:
        return 0
    sql = text(f"""INSERT INTO `{OUTPUT_TABLE}`
      (start_ts,end_ts,state,duration_sec,duration_min,start_action,end_action)
      VALUES (:start_ts,:end_ts,:state,:duration_sec,:duration_min,:start_action,:end_action)""")
    for row in rows:
        for column in ("start_ts", "end_ts"):
            row[column] = pd.Timestamp(row[column]).to_pydatetime()
    for i in range(0, len(rows), DB_BATCH_SIZE):
        conn.execute(sql, rows[i:i + DB_BATCH_SIZE])
    return len(rows)


def _stored_cycles(conn):
    """Read paired events and keep legacy discharge-only rows separate."""
    from sqlalchemy import text
    events = list(conn.execute(text(f"""SELECT id,timestamp,serial_number,action_name,result,
        source_file,cycle_start_ts FROM `{BOARD_TABLE}`
        WHERE action_name IN ('screw_scan','product_discharge')
        ORDER BY timestamp,id""")).mappings())
    scans = {}
    for event in events:
        if event["action_name"] == "screw_scan":
            start = event["timestamp"]
            if start in scans:
                raise RuntimeError(f"Duplicate stored scan at {start}")
            scans[start] = event

    # New finish rows carry the exact start timestamp. Resolve these before
    # applying chronological matching to historical events without a link.
    paired = {}
    for event in events:
        if event["action_name"] != "product_discharge" or event["cycle_start_ts"] is None:
            continue
        start = event["cycle_start_ts"]
        scan = scans.get(start)
        if (scan is None or scan["source_file"] != event["source_file"]
                or event["timestamp"] <= start or start in paired):
            raise RuntimeError(f"Invalid stored finish link for scan {start}, event {event['id']}")
        paired[start] = (scan, event)

    linked_starts = set(paired)
    pending = {}
    orphan_ends = []
    for event in events:
        source = event["source_file"]
        if event["action_name"] == "screw_scan":
            if event["timestamp"] in linked_starts:
                continue
            if source in pending:
                raise RuntimeError(f"Overlapping stored scans for {source}")
            pending[source] = event
            continue
        if event["cycle_start_ts"] is not None:
            continue
        start = pending.pop(source, None)
        if start is None:
            orphan_ends.append(event)
            continue
        paired[start["timestamp"]] = (start, event)
    if pending:
        raise RuntimeError("Found stored screw scans without a matching finish")
    return paired, orphan_ends


def _write_cycles(conn, boards):
    paired, orphan_ends = _stored_cycles(conn)
    legacy_by_source = {}
    for event in orphan_ends:
        legacy_by_source.setdefault(event["source_file"], []).append(event)
    recovered = set()
    inserts = []
    updates = []
    runtime_changed = False
    insert = text(f"""INSERT INTO `{BOARD_TABLE}`
        (timestamp,serial_number,action_name,result,source_file,cycle_start_ts)
        VALUES (:timestamp,:serial_number,:action_name,:result,:source_file,:cycle_start_ts)""")
    update = text(f"""UPDATE `{BOARD_TABLE}` SET timestamp=:timestamp,serial_number=:serial_number,
        result=:result,cycle_start_ts=:cycle_start_ts WHERE id=:id""")
    for board in boards.itertuples(index=False):
        start, end = board.start_ts.to_pydatetime(), board.end_ts.to_pydatetime()
        serial_number = None if pd.isna(board.serial_number) else board.serial_number
        scan, finish = paired.get(start, (None, None))
        if scan is None:
            # Match legacy rows only inside the cycle with shared log provenance.
            matches = [event for source in board.sources
                       for event in legacy_by_source.get(source, ())
                       if event["id"] not in recovered and start <= event["timestamp"] <= end]
            if len(matches) > 1:
                raise RuntimeError(f"Multiple legacy discharge rows match scan {start}")
            if matches:
                finish = matches[0]
                recovered.add(finish["id"])
            elif any(start <= event["timestamp"] <= end for event in orphan_ends):
                print(f"[CONFLICT] Scan {start} overlaps an unmatched legacy discharge")
                continue
        source = finish["source_file"] if finish is not None else board.source_file
        for event, ts, action, result in (
            (scan, start, "screw_scan", None),
            (finish, end, "product_discharge", board.result),
        ):
            cycle_start_ts = start if action == "product_discharge" else None
            values = {"timestamp": ts, "serial_number": serial_number,
                      "action_name": action, "result": result, "source_file": source,
                      "cycle_start_ts": cycle_start_ts}
            if event is None:
                inserts.append(values)
                runtime_changed = True
            elif (event["timestamp"], event["serial_number"], event["result"],
                  event["cycle_start_ts"]) != (ts, serial_number, result, cycle_start_ts):
                updates.append({**values, "id": event["id"]})
                runtime_changed |= event["timestamp"] != ts
    for label, statement, rows in (("insert", insert, inserts), ("update", update, updates)):
        for offset in range(0, len(rows), DB_BATCH_SIZE):
            batch = rows[offset:offset + DB_BATCH_SIZE]
            conn.execute(statement, batch)
            print(f"[WRITE] boardresult {label}: {offset + len(batch):,}/{len(rows):,} rows sent",
                  flush=True)
    return len(inserts) + len(updates), runtime_changed


def _rebuild_runtime(conn):
    paired, orphan_ends = _stored_cycles(conn)
    if not paired:
        return 0
    # Preserve older legacy runtime. An unmatched discharge inside the
    # rebuild window could represent a board whose start is unrecoverable.
    start = min(paired)
    if any(event["timestamp"] >= start for event in orphan_ends):
        print("[WARN] Runtime rebuild deferred: unmatched legacy discharges inside the rebuild window.")
        return None
    boards = pd.DataFrame(
        [(scan["timestamp"], finish["timestamp"]) for scan, finish in paired.values()],
        columns=["start_ts", "end_ts"],
    )
    intervals = build_runtime_intervals(boards)
    conn.execute(text(f"""DELETE FROM `{OUTPUT_TABLE}` WHERE start_ts >= :start"""), {"start": start})
    conn.execute(text(f"""UPDATE `{OUTPUT_TABLE}` SET end_ts=:start,
        duration_sec=TIMESTAMPDIFF(SECOND,start_ts,:start),
        duration_min=TIMESTAMPDIFF(SECOND,start_ts,:start)/60.0
        WHERE start_ts < :start AND end_ts > :start"""), {"start": start})
    return _insert_runtime(conn, intervals.to_dict("records"))


def _cache_namespace(root: Path) -> str:
    return f"{MACHINE_ID}\0{os.path.normcase(str(root.resolve()))}\0"


def _cache_file_key(namespace: str, source: str) -> bytes:
    return sha256((namespace + os.path.normcase(source)).encode("utf-8")).digest()


def _bootstrap_log_files(conn, root: Path, files: List[Path], *, force: bool):
    """On a cold cache, checkpoint older logs using the existing board history."""
    if force or not files:
        return files, 0

    namespace = _cache_namespace(root)
    file_keys = {path: _cache_file_key(namespace, str(path.relative_to(root))) for path in files}
    stored_keys = set(conn.execute(text(f"SELECT file_key FROM `{FILE_CACHE_TABLE}`")).scalars())
    if stored_keys.intersection(file_keys.values()):
        return files, 0

    latest = conn.execute(text(f"""SELECT timestamp, source_file FROM `{BOARD_TABLE}`
        WHERE action_name='screw_scan' ORDER BY timestamp DESC, id DESC LIMIT 1""")).mappings().first()
    paths_by_source = {os.path.normcase(str(path.relative_to(root))): path for path in files}
    anchor_path = paths_by_source.get(os.path.normcase(str(Path(latest["source_file"])))) if latest else None
    if anchor_path is None:
        print("[BOOTSTRAP] No saved scan with a matching log path. Reading all files.", flush=True)
        return files, 0

    try:
        anchor_day = min(latest["timestamp"].date(), _date_from_folder(anchor_path, root).date())
    except ValueError:
        print("[BOOTSTRAP] Saved scan log has no dated folder. Reading all files.", flush=True)
        return files, 0
    runtime_end = conn.execute(text(f"SELECT MAX(end_ts) FROM `{OUTPUT_TABLE}`")).scalar()
    if runtime_end is not None:
        anchor_day = min(anchor_day, runtime_end.date())
    lookback_days = int(os.environ.get("SCREW_BOOTSTRAP_LOOKBACK_DAYS", "2"))
    if lookback_days < 0:
        raise ValueError("SCREW_BOOTSTRAP_LOOKBACK_DAYS must be zero or greater")
    cutoff = anchor_day - timedelta(days=lookback_days)

    selected, baseline = [], []
    for path in files:
        try:
            log_day = _date_from_folder(path, root).date()
        except ValueError:
            log_day = None
        if path == anchor_path or log_day is None or log_day >= cutoff:
            selected.append(path)
            continue
        stats = path.stat()
        baseline.append({"file_key": file_keys[path], "source_file": str(path.relative_to(root)),
                         "size_bytes": stats.st_size, "mtime_ns": stats.st_mtime_ns})

    # An empty payload marks a file intentionally skipped at bootstrap. Its
    # fingerprint still lets the next run detect if that old log has changed.
    insert = text(f"""INSERT INTO `{FILE_CACHE_TABLE}`
        (file_key,source_file,size_bytes,mtime_ns,parser_version,payload)
        VALUES (:file_key,:source_file,:size_bytes,:mtime_ns,:parser_version,:payload)""")
    for offset in range(0, len(baseline), DB_BATCH_SIZE):
        batch = baseline[offset:offset + DB_BATCH_SIZE]
        conn.execute(insert, [{**row, "parser_version": FILE_CACHE_VERSION, "payload": b""}
                              for row in batch])
    print(f"[BOOTSTRAP] Latest saved scan={latest['timestamp']} ({anchor_path}) "
          f"| runtime end={runtime_end} | cutoff={cutoff} "
          f"| selected={len(selected):,} | older files checkpointed={len(baseline):,}", flush=True)
    return selected, len(baseline)


def _cached_log_segments(conn, root: Path, *, force: bool):
    """Return a reader that stores file snapshots in the writer's transaction."""
    from sqlalchemy import text

    namespace = _cache_namespace(root)
    counts = {"cached": 0, "parsed": 0, "changing": 0, "checkpointed": 0}
    lookup = text(f"""SELECT payload FROM `{FILE_CACHE_TABLE}`
        WHERE file_key=:file_key AND size_bytes=:size_bytes
        AND mtime_ns=:mtime_ns AND parser_version=:parser_version""")
    save = text(f"""INSERT INTO `{FILE_CACHE_TABLE}`
        (file_key,source_file,size_bytes,mtime_ns,parser_version,payload)
        VALUES (:file_key,:source_file,:size_bytes,:mtime_ns,:parser_version,:payload)
        ON DUPLICATE KEY UPDATE size_bytes=VALUES(size_bytes),
            mtime_ns=VALUES(mtime_ns), parser_version=VALUES(parser_version),
            payload=VALUES(payload)""")

    def read(path: Path):
        source = str(path.relative_to(root))
        before = path.stat()
        key = {
            "file_key": _cache_file_key(namespace, source),
            "size_bytes": before.st_size,
            "mtime_ns": before.st_mtime_ns,
            "parser_version": FILE_CACHE_VERSION,
        }
        payload = None if force else conn.execute(lookup, key).scalar()
        if payload == b"":
            counts["checkpointed"] += 1
            return
        if payload is not None:
            counts["cached"] += 1
            for row in json.loads(zlib.decompress(payload)):
                row["start_ts"] = datetime.fromisoformat(row["start_ts"])
                if row["end_ts"] is not None:
                    row["end_ts"] = datetime.fromisoformat(row["end_ts"])
                row["finishes"] = {axis: datetime.fromisoformat(ts)
                                   for axis, ts in row["finishes"].items()}
                row["source_file"] = source
                row["sources"] = {source}
                yield row
            return

        counts["parsed"] += 1
        rows = list(parse_board_log(path, root))
        after = path.stat()
        if (before.st_size, before.st_mtime_ns) == (after.st_size, after.st_mtime_ns):
            # Serialize before the cycle merge mutates the segment dictionaries.
            segments = [{field: value for field, value in row.items()
                         if field not in ("source_file", "sources")} for row in rows]
            payload = zlib.compress(json.dumps(segments, default=datetime.isoformat,
                                               separators=(",", ":")).encode("utf-8"), level=1)
            conn.execute(save, {**key, "source_file": source, "payload": payload})
        else:
            counts["changing"] += 1
            print(f"[CACHE] File changed while reading. Will recheck next run: {path}", flush=True)
        yield from rows

    return read, counts


def append_runtimebylog(df_intervals: pd.DataFrame, engine, table_name: str = OUTPUT_TABLE):
    ensure_tables(engine)
    with engine.begin() as conn:
        _insert_runtime(conn, df_intervals.to_dict("records"))