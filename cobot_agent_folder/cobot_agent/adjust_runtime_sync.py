# adjusted_runtime_sync.py
from __future__ import annotations

import time
from datetime import date, datetime, timedelta
from typing import Optional, Tuple, List

import pandas as pd
from sqlalchemy import create_engine, text

# -----------------------------
# CONFIG (edit per machine)
# -----------------------------
THIS_MACHINE_ID = "cobot3"          # e.g. screw1/screw2/cobot1/cobot2/cobot3
MYSQL_HOST = "127.0.0.1"
MYSQL_PORT = 3306
MYSQL_USER = "root"
MYSQL_PASSWORD = "ttc123"
MYSQL_DB = "newdbname_machine1"

# Source base tables
SRC_BASE = "runtimeandyield"

# Target table (single table as you requested)
DST_TABLE = "adjustedruntimeandyield"

# How far back to scan when we don't have a checkpoint yet
DEFAULT_LOOKBACK_DAYS = 45
# Re-upsert trailing window so current hour keeps updating
REFRESH_LAST_TIMEIDS = 2        # refresh last 1-2 hours (set 1 or 2)
REFRESH_LOOKBACK_DAYS = 0       # set to 1 if you want "last day" refresh too

# Batch sizes
READ_LIMIT = 200000
WRITE_CHUNK = 5000

# Runtime Adjustment Dictionary
runtime_adjustment = {
    "screw1": 1.18,
    "screw2": 1.4,
    "cobot1": 1.14,
    "cobot2": 1.17,
    "cobot3": 1.36,
}


def get_engine(mysql_host=MYSQL_HOST, mysql_port=MYSQL_PORT, mysql_user=MYSQL_USER,
               mysql_password=MYSQL_PASSWORD, mysql_db=MYSQL_DB):
    return create_engine(
        f"mysql+pymysql://{mysql_user}:{mysql_password}@{mysql_host}:{mysql_port}/{mysql_db}",
        pool_pre_ping=True,
    )


def is_screw(machine_id: str) -> bool:
    return machine_id.lower().startswith("screw")


def month_table_name(base: str, d: date) -> str:
    return f"{base}_{d.year}_{d.month:02d}"


def ensure_dst_table(engine) -> None:
    # One table that can hold many months. Primary key is (Date, TimeID).
    # We also store raw StandBy/Error/Stop for traceability.
    sql = text(f"""
        CREATE TABLE IF NOT EXISTS `{DST_TABLE}` (
            `Date` DATE NOT NULL,
            `TimeID` INT NOT NULL,
            `RunTime` DOUBLE DEFAULT 0,
            `StandByTime` DOUBLE DEFAULT 0,
            `ErrorTime` DOUBLE DEFAULT 0,
            `StopTime` DOUBLE DEFAULT 0,

            -- adjusted mapping
            `IdleTime` DOUBLE DEFAULT 0,
            `StopTimeAdj` DOUBLE DEFAULT 0,

            `YieldPass` DOUBLE DEFAULT 0,
            `YieldFailed` DOUBLE DEFAULT 0,

            `updated_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
                         ON UPDATE CURRENT_TIMESTAMP,

            PRIMARY KEY (`Date`, `TimeID`)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
    """)
    with engine.begin() as conn:
        conn.execute(sql)


def table_exists(engine, table_name: str) -> bool:
    sql = text("""
        SELECT 1
        FROM information_schema.tables
        WHERE table_schema = :db AND table_name = :t
        LIMIT 1
    """)
    df = pd.read_sql(sql, engine, params={"db": MYSQL_DB, "t": table_name})
    return not df.empty


def get_dst_checkpoint(engine) -> Optional[Tuple[date, int]]:
    # last row in adjusted table
    sql = text(f"""
        SELECT `Date`, `TimeID`
        FROM `{DST_TABLE}`
        ORDER BY `Date` DESC, `TimeID` DESC
        LIMIT 1
    """)
    df = pd.read_sql(sql, engine)
    if df.empty:
        return None
    d = pd.to_datetime(df.loc[0, "Date"]).date()
    tid = int(df.loc[0, "TimeID"])
    return d, tid

def shift_checkpoint_back(ckpt: Optional[Tuple[date, int]]) -> Optional[Tuple[date, int]]:
    """
    Move checkpoint back so we re-read & re-upsert recent rows each run.
    If checkpoint is (d, tid), return (d - REFRESH_LOOKBACK_DAYS, max(0, tid-REFRESH_LAST_TIMEIDS)).
    """
    if ckpt is None:
        return None

    ck_d, ck_tid = ckpt

    # day lookback
    if REFRESH_LOOKBACK_DAYS > 0:
        ck_d = ck_d - timedelta(days=REFRESH_LOOKBACK_DAYS)
        # when you move days back, it’s safest to reset tid so we re-read whole day range
        ck_tid = -1  # so TimeID > -1 includes all TimeIDs for that date
        return ck_d, ck_tid

    # same-day trailing hours refresh
    ck_tid = ck_tid - int(REFRESH_LAST_TIMEIDS)
    if ck_tid < 0:
        ck_tid = -1  # include all if somehow negative
    return ck_d, ck_tid


def list_source_tables_to_scan(engine, machine_id: str, start_day: date, end_day: date) -> List[str]:
    """
    Returns which source table(s) to scan between start_day..end_day inclusive.
    - screw*: monthly tables runtimeandyield_YYYY_MM
    - others: runtimeandyield (single)
    """
    if not is_screw(machine_id):
        return [SRC_BASE] if table_exists(engine, SRC_BASE) else []

    # monthly tables across range
    tables = []
    cur = date(start_day.year, start_day.month, 1)
    last = date(end_day.year, end_day.month, 1)
    while cur <= last:
        t = month_table_name(SRC_BASE, cur)
        if table_exists(engine, t):
            tables.append(t)
        # advance 1 month
        if cur.month == 12:
            cur = date(cur.year + 1, 1, 1)
        else:
            cur = date(cur.year, cur.month + 1, 1)
    return tables


def read_source_rows(engine, src_table: str, min_day: date, max_day: date,
                     checkpoint: Optional[Tuple[date, int]]) -> pd.DataFrame:
    """
    Pull rows in [min_day, max_day] and newer than checkpoint (Date, TimeID) if present.
    """
    if checkpoint is None:
        where_ckpt = ""
        params = {"min_d": min_day, "max_d": max_day, "lim": READ_LIMIT}
    else:
        ck_d, ck_tid = checkpoint
        # newer than (ck_d, ck_tid)
        where_ckpt = "AND (`Date` > :ck_d OR (`Date` = :ck_d AND `TimeID` > :ck_tid))"
        params = {"min_d": min_day, "max_d": max_day, "ck_d": ck_d, "ck_tid": ck_tid, "lim": READ_LIMIT}

    sql = text(f"""
        SELECT
            `Date`, `TimeID`,
            COALESCE(`RunTime`, 0)      AS `RunTime`,
            COALESCE(`StandByTime`, 0)  AS `StandByTime`,
            COALESCE(`ErrorTime`, 0)    AS `ErrorTime`,
            COALESCE(`StopTime`, 0)     AS `StopTime`,
            COALESCE(`YieldPass`, 0)    AS `YieldPass`,
            COALESCE(`YieldFailed`, 0)  AS `YieldFailed`
        FROM `{src_table}`
        WHERE `Date` BETWEEN :min_d AND :max_d
        {where_ckpt}
        ORDER BY `Date` ASC, `TimeID` ASC
        LIMIT :lim
    """)
    df = pd.read_sql(sql, engine, params=params)
    return df


def transform(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df

    out = df.copy()

    # Apply runtime adjustment if configured for this machine
    if THIS_MACHINE_ID in runtime_adjustment:
        factor = runtime_adjustment[THIS_MACHINE_ID]
        orig_runtime = out["RunTime"]
        orig_standby = out["StandByTime"]
        new_runtime = out["RunTime"] * factor
        new_runtime = new_runtime.astype(int)
        adjusted_time = new_runtime - orig_runtime
        new_standby = orig_standby - adjusted_time
        
        # For rows where new_standby would be negative, cap new_runtime
        neg_mask = new_standby < 0
        out.loc[neg_mask, "RunTime"] = orig_runtime + orig_standby
        out.loc[~neg_mask, "RunTime"] = new_runtime
        out.loc[~neg_mask, "StandByTime"] = new_standby
        out.loc[neg_mask, "StandByTime"] = 0

    # normalize types
    out["Date"] = pd.to_datetime(out["Date"], errors="coerce").dt.date
    out["TimeID"] = pd.to_numeric(out["TimeID"], errors="coerce").fillna(0).astype(int)

    for c in ["RunTime", "StandByTime", "ErrorTime", "StopTime", "YieldPass", "YieldFailed"]:
        if c in out.columns:
            out[c] = pd.to_numeric(out[c], errors="coerce").fillna(0.0)

    # adjusted mapping (matches your dashboard logic)
    out["IdleTime"] = out["StandByTime"]
    out["StopTimeAdj"] = out["ErrorTime"] + out["StopTime"]

    # Keep only columns we insert
    out = out[[
        "Date", "TimeID",
        "RunTime", "StandByTime", "ErrorTime", "StopTime",
        "IdleTime", "StopTimeAdj",
        "YieldPass", "YieldFailed",
    ]]

    # drop bad dates
    out = out[out["Date"].notna()]

    # de-dup just in case
    out = out.sort_values(["Date", "TimeID"]).drop_duplicates(subset=["Date", "TimeID"], keep="last")

    return out


def upsert(engine, df: pd.DataFrame) -> int:
    if df.empty:
        return 0

    cols = list(df.columns)
    col_sql = ", ".join(f"`{c}`" for c in cols)
    val_sql = ", ".join(f":{c}" for c in cols)

    # update everything except PK
    updates = ", ".join(
        f"`{c}`=VALUES(`{c}`)" for c in cols if c not in ("Date", "TimeID")
    )

    sql = text(f"""
        INSERT INTO `{DST_TABLE}` ({col_sql})
        VALUES ({val_sql})
        ON DUPLICATE KEY UPDATE {updates}
    """)

    total = 0
    with engine.begin() as conn:
        # chunked executemany
        records = df.to_dict("records")
        for i in range(0, len(records), WRITE_CHUNK):
            chunk = records[i:i + WRITE_CHUNK]
            conn.execute(sql, chunk)
            total += len(chunk)
    return total


def run_once(
    this_machine_id=THIS_MACHINE_ID,
    mysql_host=MYSQL_HOST,
    mysql_port=MYSQL_PORT,
    mysql_user=MYSQL_USER,
    mysql_password=MYSQL_PASSWORD,
    mysql_db=MYSQL_DB,
    engine=None,
):
    owns_engine = engine is None

    if engine is None:
        engine = get_engine(
            mysql_host=mysql_host,
            mysql_port=mysql_port,
            mysql_user=mysql_user,
            mysql_password=mysql_password,
            mysql_db=mysql_db,
        )

    try:
        ensure_dst_table(engine)

        now = datetime.now().date()
        checkpoint = get_dst_checkpoint(engine)

        if checkpoint is None:
            start_day = now - timedelta(days=DEFAULT_LOOKBACK_DAYS)
            ckpt = None
        else:
            ck_d, ck_tid = checkpoint
            start_day = max(
                date(2000, 1, 1),
                ck_d - timedelta(days=2)
            )
            ckpt = shift_checkpoint_back(checkpoint)

        end_day = now + timedelta(days=1)

        src_tables = list_source_tables_to_scan(
            engine,
            this_machine_id,
            start_day,
            end_day,
        )

        if not src_tables:
            print(
                f"[WARN] No source tables found for "
                f"{this_machine_id} in DB={mysql_db}"
            )
            return

        total_read = 0
        total_written = 0

        for table_name in src_tables:
            df = read_source_rows(
                engine,
                table_name,
                start_day,
                end_day,
                ckpt,
            )

            total_read += len(df)

            df2 = transform(df)
            written = upsert(engine, df2)
            total_written += written

            print(
                f"[OK] {table_name}: "
                f"read={len(df)} "
                f"transformed={len(df2)} "
                f"upserted={written}"
            )

        print(
            f"[DONE] total_read={total_read} "
            f"total_upserted={total_written} "
            f"checkpoint={checkpoint}"
        )

    finally:
        # Only dispose engines created locally by this function.
        # Do not dispose the shared Flask engine.
        if owns_engine:
            engine.dispose()

if __name__ == "__main__":
    # One-shot:
    run_once()

    # Or continuous sync (uncomment):
    # run_forever(interval_seconds=30)