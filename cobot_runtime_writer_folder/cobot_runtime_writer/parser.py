from __future__ import annotations
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import pandas as pd

from .config import DB_BATCH_SIZE, VISION_COLUMNS
from .log_files import date_from_hourly_filename, list_hourly_log_files

LOG_TS = r"(?P<ts>\d{2}:\d{2}:\d{2})"

def parse_time(ts: str, base_date: str) -> pd.Timestamp:
    return pd.to_datetime(f"{base_date} {ts}")

def build_machine_event_log_df(log_lines: List[str], 
                               base_date: str, 
                               source_file: str,
                               line_context: Optional[Dict[str, Any]] = None) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """
    Output columns:
      timestamp, action_name, result, source_file
    """
    events: List[Dict[str, Any]] = []
    boards: List[Dict[str, Any]] = []

    # Reusing this mutable context carries the final timestamped line across
    # 1,000-line batches and hourly log files.
    if line_context is None:
        line_context = {}

    vision = line_context.setdefault("vision", {})

    for line in log_lines:
        m = re.search(LOG_TS, line)
        if not m:
            continue

        ts = parse_time(m.group("ts"), base_date)

        # Run this before event classification: recognized lines below use
        # ``continue`` but must still participate in consecutive-line checks.
        prev_line_ts = line_context.get("timestamp")
        prev_line = line_context.get("line")
        prev_source_file = line_context.get("source_file")
        if prev_line_ts is not None:
            delta = (ts - pd.Timestamp(prev_line_ts)).total_seconds()
            if delta > 30:
                # These boundaries make the missing-log span itself IDLE.  At
                # the end boundary, the state builder restores the prior mode.
                events.append({
                    "timestamp": pd.Timestamp(prev_line_ts),
                    "action_name": "large_time_gap",
                    "result": f"{delta} seconds",
                    "source_file": prev_source_file or source_file,
                })
                events.append({
                    "timestamp": ts,
                    "action_name": "large_time_gap_end",
                    "result": f"{delta} seconds",
                    "source_file": source_file,
                })
                # print(f"Warning: Large time gap ({delta} seconds) between log lines:")
                # print(f"  Previous line ({prev_source_file or source_file}): {prev_line}")
                # print(f"  Current line ({source_file}): {line}")

        line_context["timestamp"] = ts
        line_context["line"] = line
        line_context["source_file"] = source_file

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
        if "Product is entering" in line or "產品進入" in line or "产品进入" in line or "?品?入" in line:
            events.append({"timestamp": ts, "action_name": "product_enter", "result": None, "source_file": source_file})
            vision.setdefault("board_enter_timestamp", ts)
            continue

        command = re.search(
            r"(?:Send\s+|发送|發送)\s*Robot1:\s*Get1([12])\s*$", line
        )
        if command:
            vision.pop("pending_start", None)
            vision["vision_cycle_no"] = int(command.group(1))
            continue

        if "Scanner read code Pass , ProductSN: " in line or "成功, ProductSN: " in line:
            sn_match = re.search(r"ProductSN: (\S+)", line)
            if sn_match and "board_enter_timestamp" in vision:
                vision["serial_number"] = sn_match.group(1)
            continue

        if any(marker in line for marker in (
            'Collecting image of "DnMark1"',
            '正在采集视觉任务"DnMark1"的图像',
            '正在採集視覺任務"DnMark1"的圖像',
            '正在采集視覺任務"DnMark1"的圖像',
        )):
            if "board_enter_timestamp" in vision and "vision_cycle_no" in vision:
                start = {
                    "timestamp": ts,
                    "serial_number": vision.get("serial_number"),
                    "action_name": "vision_start",
                    "result": None,
                    "source_file": source_file,
                    "board_enter_timestamp": vision["board_enter_timestamp"],
                    "vision_cycle_no": vision["vision_cycle_no"],
                }
                boards.append(start)
                vision["pending_start"] = start
            continue

        if any(marker in line for marker in (
            "CCDn1Check-1 Recogize Pass",
            "CCDn1Check-1 Recognize Pass",
            "CCDn1Check-1 识别成功",
            "CCDn1Check-1 識別成功",
        )):
            start = vision.pop("pending_start", None)
            if start is not None:
                boards.append({
                    **start, "timestamp": ts, "source_file": source_file,
                    "action_name": "vision_end", "result": "OK",
                })
            continue

        # PRODUCT DISCHARGE
        if "Product discharge with OK state" in line or "正常排出" in line or "正常排出" in line:
            events.append({"timestamp": ts, "action_name": "product_discharge", "result": "OK", "source_file": source_file})
            vision.clear()

            continue
        if "Product discharge with NG state" in line or "異常排出" in line or "异常排出" in line:
            events.append({"timestamp": ts, "action_name": "product_discharge", "result": "NG", "source_file": source_file})
            vision.clear()
            continue

    df = pd.DataFrame(events)
    df_boards = pd.DataFrame(boards, columns=VISION_COLUMNS)

    if df.empty:
        df = pd.DataFrame(columns=["timestamp", "action_name", "result", "source_file"])
    else:
        df["timestamp"] = pd.to_datetime(df["timestamp"])
        df = df.sort_values("timestamp").reset_index(drop=True)
        df = df.drop_duplicates(subset=["timestamp", "action_name", "result", "source_file"], keep="first").reset_index(drop=True)

    return df, df_boards

def build_events_and_boards_from_month_folders(root: str | Path) -> Tuple[pd.DataFrame, pd.DataFrame]:
    files = list_hourly_log_files(root)
    if not files:
        print("[DEBUG] No matching YYYY_MM/YYYY_MM_DD_HH.txt files found.")
        return (
            pd.DataFrame(columns=["timestamp", "action_name", "result", "source_file"]),
            pd.DataFrame(columns=VISION_COLUMNS),
        )

    frames = []
    board_frames = []
    line_context: Dict[str, Any] = {}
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
                    df, df_boards = build_machine_event_log_df(
                        line_batch, base_date=base_date, source_file=str(f),
                        line_context=line_context,
                    )
                    event_count += len(df)
                    if not df.empty:
                        frames.append(df)
                    if not df_boards.empty:
                        board_frames.append(df_boards)
                    line_batch = [] # start a fresh batch after processing

                # This processes the last batch of lines that havent reached DB_BATCH_SIZE
                if line_batch:
                    df, df_boards = build_machine_event_log_df(
                        line_batch, base_date=base_date, source_file=str(f),
                        line_context=line_context,
                    )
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
        out = out.sort_values("timestamp", kind="mergesort").reset_index(drop=True)

    if not board_frames:
        print("[DEBUG] Log files were read, but no recognized board events were found.")
        df_boards = pd.DataFrame(columns=["timestamp", "serial_number", "action_name", "result", "source_file"])
    else:
        out_boards = pd.concat(board_frames, ignore_index=True)
        out_boards["timestamp"] = pd.to_datetime(out_boards["timestamp"])
        out_boards = out_boards.sort_values("timestamp", kind="mergesort").reset_index(drop=True)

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
    vision_sink=None,
):
    """Pause file parsing whenever 1,000 recognized machine events accumulate."""
    pending_events: List[Dict[str, Any]] = []
    line_context: Dict[str, Any] = {}

    def parse_batch(lines, base_date, source_file):
        events, vision_rows = build_machine_event_log_df(
            lines, base_date, source_file, line_context=line_context
        )
        if vision_sink is not None and not vision_rows.empty:
            vision_sink(vision_rows)
        pending_events.extend(events.to_dict("records"))

    for path in (files if files is not None else list_hourly_log_files(root)):
        base_date = date_from_hourly_filename(path)
        if not base_date:
            continue

        source_file = str(path)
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
                        # Preserve the latest skipped line as boundary context,
                        # so the first newly processed line can still be
                        # compared with it during incremental sync.
                        line_context["timestamp"] = line_timestamp
                        line_context["line"] = line
                        line_context["source_file"] = str(path)
                        continue
                    line_batch.append(line)
                    if len(line_batch) < DB_BATCH_SIZE:
                        continue
                    parse_batch(line_batch, base_date, source_file)
                    line_batch = []

                    while len(pending_events) >= DB_BATCH_SIZE:
                        yield pending_events[:DB_BATCH_SIZE]
                        pending_events = pending_events[DB_BATCH_SIZE:]

                if line_batch:
                    parse_batch(line_batch, base_date, source_file)
                    while len(pending_events) >= DB_BATCH_SIZE:
                        yield pending_events[:DB_BATCH_SIZE]
                        pending_events = pending_events[DB_BATCH_SIZE:]

        except Exception as exc:
            if vision_sink is not None:
                raise
            print(f"Warning: failed to stream {path}: {exc}")

    if pending_events:
        yield pending_events
