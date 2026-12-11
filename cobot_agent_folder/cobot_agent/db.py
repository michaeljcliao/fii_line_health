from __future__ import annotations

from datetime import date
from functools import lru_cache

from sqlalchemy import URL, create_engine

from .config import (
    ERROR_TABLE_BASE,
    MYSQL_DB,
    MYSQL_HOST,
    MYSQL_PASSWORD,
    MYSQL_PORT,
    MYSQL_USER,
    TABLE_NAME_BASE,
)

# the SQLAlchemy engine owns the database connection pool. With the cache, 
# your cobot agent’s API requests and sync workers share one engine per process. 
# When a job returns a connection to the pool, the next job can reuse it 
# instead of opening a fresh connection to MySQL
@lru_cache(maxsize=1)
def get_engine():
    return create_engine(
        # mysql+pymysql tells SQLAlchemy to use MySQL dialect with PyMySQL Driver
        URL.create(
            "mysql+pymysql", username=MYSQL_USER, password=MYSQL_PASSWORD,
            host=MYSQL_HOST, port=MYSQL_PORT, database=MYSQL_DB,
        ),

        pool_size=3, # keeps up to 3 connections for reuse
        max_overflow=1, # allows 1 extra connection
        pool_timeout=15, # if all 4 are busy, caller waits up to 15 secs before getting timeout error
        pool_recycle=300, # turn off a pool and re-connect after 300 secs
        pool_pre_ping=True, # check whether a pool connection is alive before handing to the caller

        connect_args={
            "connect_timeout": 10,
            "read_timeout": 30,
            "write_timeout": 30,
        },
    )

def _runtime_table_name(machine_id: str, ref_day: date) -> str:
    # keep your prior behavior for screws (monthly tables)
    # adjust if your local DB uses only a single table.
    # if machine_id.startswith("screw"):
    #     return f"{TABLE_NAME_BASE}_{ref_day.year}_{ref_day.month:02d}"
    return TABLE_NAME_BASE


def _error_table_name(machine_id: str, ref_day: date) -> str:
    if machine_id.startswith("screw"):
        return f"{ERROR_TABLE_BASE}_{ref_day.year}_{ref_day.month:02d}"
    return ERROR_TABLE_BASE