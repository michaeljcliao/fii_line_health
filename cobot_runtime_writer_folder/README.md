# Cobot runtime log writer

Copy `runtimebylog_writer_cobot.py` and `cobot_runtime_writer/` together beside
the cobot agent. The agent still imports `run_once(engine=...)` from the same
module and supplies its existing SQLAlchemy engine.

| File | Responsibility |
|---|---|
| `runtimebylog_writer_cobot.py` | Standalone entry point and compatibility imports |
| `cobot_runtime_writer/config.py` | Station paths, table names, batch size, and database defaults |
| `cobot_runtime_writer/log_files.py` | Hourly discovery, filename timestamps, and candidate selection |
| `cobot_runtime_writer/parser.py` | Multilingual log parsing and streaming event batches |
| `cobot_runtime_writer/intervals.py` | Runtime state transitions, interval merging, and synthetic tail |
| `cobot_runtime_writer/storage.py` | MySQL tables, deduplication, checkpoints, and writes |
| `cobot_runtime_writer/sync.py` | Incremental sync orchestration and `run_once` |
| `cobot_runtime_writer/export.py` | CSV export helper |

For standalone use, install pandas, SQLAlchemy, and PyMySQL, set
`COBOT_MYSQL_PASSWORD` to the station password, and run
`python runtimebylog_writer_cobot.py`. The agent's injected-engine path does not
need this variable. Set station paths and standalone database defaults in
`config.py`.

Incremental sync retains the original timestamp cutoff, deduplication SQL,
checkpoint writes, and row counts. The existing `force` argument is accepted
for compatibility. In this version it does not bypass the timestamp cutoff.
