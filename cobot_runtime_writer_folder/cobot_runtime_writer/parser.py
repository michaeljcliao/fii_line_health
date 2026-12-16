from __future__ import annotations
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import pandas as pd

from .config import DB_BATCH_SIZE
from .log_files import date_from_hourly_filename, list_hourly_log_files

LOG_TS = r"(?P<ts>\d{2}:\d{2}:\d{2})"

def parse_time(ts: str, base_date: str) -> pd.Timestamp:
    return pd.to_datetime(f"{base_date} {ts}")

def build_machine_event_log_df(log_lines: List[str], base_date: str, source_file: str) -> pd.DataFrame:
    """
    Output columns:
      timestamp, action_name, result, source_file
    """
    events: List[Dict[str, Any]] = []
    boards: List[Dict[str, Any]] = []

    for line in log_lines:
        m = re.search(LOG_TS, line)
        if not m:
            continue

        ts = parse_time(m.group("ts"), base_date)

        # STOP
        if "The machine is stop" in line or "機臺已停止運行" in line or "已停止运行" in line:
            events.append({"timestamp": ts, "action_name": "machine_stop", "result": None, "source_file": source_file})
            continue

        # OPERATOR ACTION
        if "The operator sure ignore" in line or "操作員已確認屏蔽" in line or "操作员已确认屏蔽" in line:
            events.append({"timestamp": ts, "action_name": "operator_action", "result": None, "source_file": source_file})
            continue

        # SYSTEM FREE DISK
        if "free space" in line:
            events.append({"timestamp": ts, "action_name": "disk_free_space", "result": None, "source_file": source_file})
            continue

        # START/RUN (kept for completeness; not used by state machine below)
        if "The machine start to run" in line or "機臺開始運行" in line or "开始运行" in line:
            events.append({"timestamp": ts, "action_name": "machine_start_run", "result": None, "source_file": source_file})
            continue
        if "Robot connect successful." in line or "連接成功" in line or "连接成功" in line:
            events.append({"timestamp": ts, "action_name": "machine_start_run", "result": None, "source_file": source_file})
            continue

        # PRODUCT ENTER
        if "Product is entering" in line or "產品進入" in line or "产品进入" in line:
            events.append({"timestamp": ts, "action_name": "product_enter", "result": None, "source_file": source_file})
            # boards.append({"timestamp": ts, "serial_number": None, "action_name": "product_enter", "result": None, "source_file": source_file})
            continue

        # Record the scan time even when the scanner supplies no product ID.
        if re.search(r"ProductSN\s*:\s*Ignore\b", line, re.IGNORECASE):
            boards.append({
                "timestamp": ts, "serial_number": None, "action_name": "sn_capture",
                "result": "IGNORED", "source_file": source_file,
            })
            continue

        # SN CAPTURE
        if "Scanner read code Pass , ProductSN: " in line or "成功, ProductSN: " in line:
            # Extract serial number if available
            sn_match = re.search(r"ProductSN: (\w+)", line)
            serial_number = sn_match.group(1) if sn_match else None
            boards.append({"timestamp": ts, "serial_number": serial_number, "action_name": "sn_capture", "result": None, "source_file": source_file})

        # PRODUCT DISCHARGE
        if "Product discharge with OK state" in line or "正常排出" in line or "正常排出" in line:
            events.append({"timestamp": ts, "action_name": "product_discharge", "result": "OK", "source_file": source_file})
            boards.append({"timestamp": ts, "serial_number": None, "action_name": "product_discharge", "result": "OK", "source_file": source_file})

            continue
        if "Product discharge with NG state" in line or "異常排出" in line or "异常排出" in line:
            events.append({"timestamp": ts, "action_name": "product_discharge", "result": "NG", "source_file": source_file})
            boards.append({"timestamp": ts, "serial_number": None, "action_name": "product_discharge", "result": "NG", "source_file": source_file})
            continue

    df = pd.DataFrame(events)
    df_boards = pd.DataFrame(boards)

    if df.empty:
        df = pd.DataFrame(columns=["timestamp", "action_name", "result", "source_file"])
    else:
        df["timestamp"] = pd.to_datetime(df["timestamp"])
        df = df.sort_values("timestamp").reset_index(drop=True)
        df = df.drop_duplicates(subset=["timestamp", "action_name", "result", "source_file"], keep="first").reset_index(drop=True)

    if df_boards.empty:
        df_boards = pd.DataFrame(columns=["timestamp", "serial_number", "action_name", "result", "source_file"])
    else:
        df_boards["timestamp"] = pd.to_datetime(df_boards["timestamp"])
        df_boards = df_boards.sort_values("timestamp", kind="stable").reset_index(drop=True)
        df_boards = df_boards.drop_duplicates(subset=["timestamp", "serial_number", "action_name", "result", "source_file"], keep="first").reset_index(drop=True)
        # Only the serial number belongs to subsequent board events. Forward
        # filling every column can incorrectly copy an earlier OK/NG result.
        captures = df_boards["action_name"].eq("sn_capture")
        previous_scan = df_boards["serial_number"].where(captures).shift()
        df_boards.loc[~captures, "serial_number"] = previous_scan[~captures]
        

    return df, df_boards

def build_events_and_boards_from_month_folders(root: str | Path) -> Tuple[pd.DataFrame, pd.DataFrame]:
    files = list_hourly_log_files(root)
    if not files:
        print("[DEBUG] No matching YYYY_MM/YYYY_MM_DD_HH.txt files found.")
        return (
            pd.DataFrame(columns=["timestamp", "action_name", "result", "source_file"]),
            pd.DataFrame(columns=["timestamp", "serial_number", "action_name", "result", "source_file"]),
        )

    frames = []
    board_frames = []
    for f in files:
        base_date = date_from_hourly_filename(f)
        if not base_date:
            continue

        line_count = 0
        event_count = 0
        try:
            with open(f, "r", encoding="utf-8", errors="ignore") as fh:
                line_batch = []
                for raw_line in fh:
                    line = raw_line.rstrip("\n")
                    if not line.strip():
                        continue
                    line_batch.append(line)
                    line_count += 1
                    # Use like a while loop, if true code goes back to the top of
                    # the loop and read the next line
                    if len(line_batch) < DB_BATCH_SIZE:
                        continue
                    df, df_boards = build_machine_event_log_df(line_batch, base_date=base_date, source_file=str(f))
                    event_count += len(df)
                    if not df.empty:
                        frames.append(df)
                    if not df_boards.empty:
                        board_frames.append(df_boards)
                    line_batch = [] # start a fresh batch after processing

                # This processes the last batch of lines that havent reached DB_BATCH_SIZE
                if line_batch:
                    df, df_boards = build_machine_event_log_df(line_batch, base_date=base_date, source_file=str(f))
                    event_count += len(df)
                    if not df.empty:
                        frames.append(df)
                    if not df_boards.empty:
                        board_frames.append(df_boards)
        except Exception as e:
            print(f"Warning: failed to read {f}: {e}")
            continue

        print(f"[DEBUG] Parsed {line_count:,} line(s), found {event_count:,} event(s): {f.name}")

    if not frames:
        print("[DEBUG] Log files were read, but no recognized machine events were found.")
        out = pd.DataFrame(columns=["timestamp", "action_name", "result", "source_file"])
    else:
        out = pd.concat(frames, ignore_index=True)
        out["timestamp"] = pd.to_datetime(out["timestamp"])
        out = out.sort_values("timestamp").reset_index(drop=True)

    if not board_frames:
        print("[DEBUG] Log files were read, but no recognized board events were found.")
        df_boards = pd.DataFrame(columns=["timestamp", "serial_number", "action_name", "result", "source_file"])
    else:
        out_boards = pd.concat(board_frames, ignore_index=True)
        out_boards["timestamp"] = pd.to_datetime(out_boards["timestamp"])
        out_boards = out_boards.sort_values("timestamp", kind="stable").reset_index(drop=True)
        # A capture and discharge can straddle two hourly text files.
        captures = out_boards["action_name"].eq("sn_capture")
        previous_scan = out_boards["serial_number"].where(captures).shift()
        out_boards.loc[~captures, "serial_number"] = previous_scan[~captures]

    print(
        f"[DEBUG] Built {len(out):,} total event(s) from "
        f"{out['timestamp'].min()} through {out['timestamp'].max()}."
    )

    return out, out_boards

# Out-dated function, not used anywhere
# def build_events_from_month_folders(root: str | Path) -> pd.DataFrame:
#     """Backward-compatible event-only parser."""
#     events, _ = build_events_and_boards_from_month_folders(root)
#     return events

def iter_event_batches(
    root: str | Path,
    files: Optional[List[Path]] = None,
    after_timestamp: Optional[pd.Timestamp] = None,
):
    """Pause file parsing whenever 1,000 recognized machine events accumulate."""
    pending_events: List[Dict[str, Any]] = []
    pending_boards: List[Dict[str, Any]] = []
    for path in (files if files is not None else list_hourly_log_files(root)):
        base_date = date_from_hourly_filename(path)
        if not base_date:
            continue
        try:
            with open(path, "r", encoding="utf-8", errors="ignore") as handle:
                line_batch = []
                for raw_line in handle:
                    line = raw_line.rstrip("\n")
                    if not line.strip():
                        continue
                    match = re.search(LOG_TS, line)
                    if not match:
                        continue
                    line_timestamp = parse_time(match.group("ts"), base_date)
                    # after_timestamp is the latest end_ts found in the db table
                    # so only line_stamp strictly after the after_timestamp is parsed
                    if after_timestamp is not None and line_timestamp <= after_timestamp:
                        continue
                    line_batch.append(line)
                    if len(line_batch) < DB_BATCH_SIZE:
                        continue
                    events, boards = build_machine_event_log_df(line_batch, base_date, str(path))
                    pending_events.extend(events.to_dict("records"))
                    pending_boards.extend(boards.to_dict("records"))
                    line_batch = []
                    while len(pending_events) >= DB_BATCH_SIZE:
                        event_batch = pending_events[:DB_BATCH_SIZE]
                        pending_events = pending_events[DB_BATCH_SIZE:]
                        cutoff = pd.Timestamp(event_batch[-1]["timestamp"])
                        # this cutoff from the event batch controls the number 
                        # of board rows, could be zero
                        board_batch = [r for r in pending_boards if pd.Timestamp(r["timestamp"]) <= cutoff]
                        pending_boards = [r for r in pending_boards if pd.Timestamp(r["timestamp"]) > cutoff]
                        # next(_, _) is called; both batch are still there when
                        # the next pair is asked for, starting from the same reading position
                        yield event_batch, board_batch
                if line_batch:
                    events, boards = build_machine_event_log_df(line_batch, base_date, str(path))
                    pending_events.extend(events.to_dict("records"))
                    pending_boards.extend(boards.to_dict("records"))
                    while len(pending_events) >= DB_BATCH_SIZE:
                        event_batch = pending_events[:DB_BATCH_SIZE]
                        pending_events = pending_events[DB_BATCH_SIZE:]
                        cutoff = pd.Timestamp(event_batch[-1]["timestamp"])
                        board_batch = [r for r in pending_boards if pd.Timestamp(r["timestamp"]) <= cutoff]
                        pending_boards = [r for r in pending_boards if pd.Timestamp(r["timestamp"]) > cutoff]
                        yield event_batch, board_batch
        except Exception as exc:
            print(f"Warning: failed to stream {path}: {exc}")
    if pending_events or pending_boards:
        yield pending_events, pending_boards
