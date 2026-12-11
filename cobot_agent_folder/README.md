# Cobot machine agent

| File | Responsibility |
|---|---|
| `machine_agent_direct_cobot.py` | Starts the Flask app and the two sync workers when run directly |
| `cobot_agent/config.py` | Machine settings, MySQL configuration, file directories and sync intervals |
| `cobot_agent/db.py` | Shared SQLAlchemy engine and table-name selection |
| `cobot_agent/runtime.py` | Runtime and yield summaries and live counter state |
| `cobot_agent/cycle_time.py` | Cycle and gap statistics, including the existing cache |
| `cobot_agent/time_utils.py` | Date, time and interval helpers shared by runtime and error reporting |
| `cobot_agent/sync_jobs.py` | Scheduled sync, manual sync and log ingestion |
| `cobot_agent/routes/` | Machine status, cycle and OEE logs, sync, file transfer and error endpoints |

## Deploy on the existing agent machine

Copy the entry script and the `cobot_agent/` folder alongside your existing
`adjust_runtime_sync.py` and `runtimebylog_writer_cobot.py`. Keep the writers'
existing settings and dependencies. The writers are required by the direct
launcher and are supplied by your existing deployment.

Install the agent dependencies with `python -m pip install -r requirements.txt`
using Python 3.10 or later. Set the variables below in your service configuration
or launch shell before starting the agent. Use the corresponding values from your
current deployment. Keep the password in private service configuration.

| Required variable | Original setting |
|---|---|
| `COBOT_MACHINE_ID` | `THIS_MACHINE_ID` |
| `COBOT_MYSQL_USER` | `MYSQL_USER` |
| `COBOT_MYSQL_PASSWORD` | `MYSQL_PASSWORD` |
| `COBOT_MYSQL_DB` | `MYSQL_DB` |
| `COBOT_UPLOAD_DIR` | `UPLOAD_DIR` |
| `COBOT_EXPORT_DIR` | `EXPORT_DIR` |

Set `COBOT_MACHINE_NAME` to retain the existing dashboard label. It defaults to
the machine ID. MySQL defaults to `127.0.0.1:3306`. Override that with
`COBOT_MYSQL_HOST` and `COBOT_MYSQL_PORT` if needed. The HTTP server defaults to
`0.0.0.0:7001`. Set `COBOT_HTTP_HOST` and `COBOT_HTTP_PORT` to override it.

Run `python machine_agent_direct_cobot.py`. Use one agent process per station so
the workers share the in-process lock and the API shares the live snapshots.
Adjusted sync defaults to 20 seconds between loop iterations. Log ingestion
defaults to 300 seconds. The optional variables `COBOT_ADJUSTED_SYNC_INTERVAL`
and `COBOT_RUNTIME_LOG_INTERVAL` take seconds. Importing
`machine_agent_direct_cobot:app` alone starts only the HTTP app.

The dashboard-facing methods, paths and successful response fields carry over.
The cycle endpoint uses the second, active implementation from the original
file. The upload endpoint returns HTTP 400 for missing files and filenames
that refer to paths. The station archive remains a binary in-memory ZIP.
