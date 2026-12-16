"""Preview or repair one production date. Pause the writer before applying."""
import argparse
from datetime import date, timedelta

from sqlalchemy import text
from cobot_runtime_writer.config import BOARD_TABLE, LOG_FOLDER
from cobot_runtime_writer.log_files import date_from_hourly_filename, list_hourly_log_files
from cobot_runtime_writer.parser import build_machine_event_log_df
from cobot_runtime_writer.storage import get_engine


def pairs(day):
    pending = None
    previous = None
    for path in sorted(list_hourly_log_files(LOG_FOLDER), key=lambda p: p.name):
        day_text = date_from_hourly_filename(path)
        if day_text not in {day.isoformat(), (day - timedelta(days=1)).isoformat()}:
            continue
        hour = path.stem
        from datetime import datetime
        stamp = datetime.strptime(hour, "%Y_%m_%d_%H")
        if previous is None or stamp - previous != timedelta(hours=1):
            pending = None
        previous = stamp
        with path.open(encoding="utf-8", errors="replace") as stream:
            _, boards = build_machine_event_log_df(list(stream), day_text, str(path))
        for row in boards.to_dict("records"):
            if row["action_name"] == "sn_capture":
                pending = row if row["result"] == "IGNORED" else None
            elif row["action_name"] == "product_discharge":
                if pending and row["timestamp"].date() == day and pending["timestamp"] < row["timestamp"]:
                    yield pending, row
                pending = None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("day", type=date.fromisoformat)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    engine = get_engine()
    print(engine.url.database, BOARD_TABLE, "APPLY" if args.apply else "PREVIEW")
    count = 0
    with engine.begin() as conn:
        for scan, discharge in pairs(args.day):
            params = dict(start=scan["timestamp"].to_pydatetime(),
                          end=discharge["timestamp"].to_pydatetime(), src=scan["source_file"])
            query = f"""SELECT id, timestamp, action_name, serial_number, result, source_file
                        FROM `{BOARD_TABLE}` WHERE timestamp BETWEEN :start AND :end
                        AND action_name IN ('sn_capture','product_discharge') ORDER BY timestamp,id"""
            if args.apply:
                query += " FOR UPDATE"
            rows = conn.execute(text(query), params).mappings().all()
            captures = [r for r in rows if r["action_name"] == "sn_capture"]
            exits = [r for r in rows if r["action_name"] == "product_discharge"]
            if len(exits) != 1 or len(captures) > 1:
                print("Skip ambiguous or missing discharge", params["end"])
                continue
            out = exits[0]
            if (out["timestamp"] != params["end"] or out["source_file"] != discharge["source_file"]
                    or out["result"] != discharge["result"]):
                print("Skip discharge mismatch", params["end"])
                continue
            if captures:
                old = captures[0]
                if (old["timestamp"] != params["start"] or old["source_file"] != params["src"]
                        or old["result"] != "IGNORED" or old["serial_number"] is not None):
                    print("Skip conflicting capture", params["start"])
                    continue
                if out["serial_number"] is None:
                    continue
            count += 1
            print("Discharge ID", out["id"], params["end"], "add scan", not captures,
                  "clear SN", out["serial_number"] is not None)
            if args.apply:
                if not captures:
                    conn.execute(text(f"""INSERT INTO `{BOARD_TABLE}`
                        (timestamp, action_name, serial_number, result, source_file)
                        VALUES (:start, 'sn_capture', NULL, 'IGNORED', :src)"""), params)
                conn.execute(text(f"UPDATE `{BOARD_TABLE}` SET serial_number=NULL WHERE id=:id"),
                             {"id": out["id"]})
    print("Pairs to repair" if not args.apply else "Pairs repaired", count)


if __name__ == "__main__":
    main()
