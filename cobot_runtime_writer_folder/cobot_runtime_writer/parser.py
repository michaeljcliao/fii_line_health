from __future__ import annotations

import re
from datetime import datetime, timedelta
from pathlib import Path
from time import monotonic
from typing import Any, Callable, Dict, Iterable, Optional
import pandas as pd

from .config import BAD_RE, MACHINE_ID, TIME_RE
from .log_files import _date_from_folder, list_board_log_files, read_log


def _parts(line: str):
    match = TIME_RE.match(line.rstrip("\r\n"))
    return (match.group("time"), match.group("message").strip()) if match else None


BOARD_COLUMNS = ["start_ts", "end_ts", "serial_number", "result", "source_file"]
SCAN = "Scanning the barcode"
FINISHES = {"XY1 screw finish", "XY2 screw finish"}
SERIAL_RE = re.compile(r'"serial_number"\s*:\s*"([^"\r\n]+)"')


def parse_board_log(path: Path, root: str | Path):
    """Yield every scan segment. The folder date anchors the final scan."""
    lines = read_log(path)
    scan_indices = [i for i, line in enumerate(lines) if (parts := _parts(line)) and parts[1] == SCAN]
    if not scan_indices:
        return
    date = _date_from_folder(path, root)
    source = str(path.relative_to(Path(root)))
    next_scan_clock = None
    for index, stop in reversed(list(zip(scan_indices, scan_indices[1:] + [len(lines)]))):
        clock = _parts(lines[index])[0]
        # Walk backward across midnight, ignoring small clock reversals.
        if next_scan_clock and clock >= "12:00:00" > next_scan_clock:
            if datetime.strptime(clock, "%H:%M:%S") - datetime.strptime(next_scan_clock, "%H:%M:%S") > timedelta(hours=12):
                date -= timedelta(days=1)
        next_scan_clock = clock
        start = datetime.fromisoformat(f"{date:%Y-%m-%d}T{clock}")
        finishes = {}
        for line in lines[index + 1:stop]:
            parts = _parts(line)
            if parts and parts[1] in FINISHES:
                finish = datetime.fromisoformat(f"{date:%Y-%m-%d}T{parts[0]}")
                if finish < start and start - finish > timedelta(hours=12):
                    finish += timedelta(days=1)
                finishes.setdefault(parts[1], finish)
        serials = {serial.strip() for line in lines[index + 1:stop]
                   for serial in SERIAL_RE.findall(line) if serial.strip()}
        if len(serials) > 1:
            print(f"[CONFLICT] Multiple serials in scan {start} from {source}")
        end = max(finishes.values()) if FINISHES == finishes.keys() else None
        if end is not None and (min(finishes.values()) < start or end <= start):
            end = None
        yield {
            "start_ts": start,
            "end_ts": end,
            "finishes": finishes,
            "sources": {source},
            "serial_number": next(iter(serials)) if len(serials) == 1 else None,
            "serial_conflict": len(serials) > 1,
            "result": "NG" if any(BAD_RE.search(line) for line in lines[index:stop]) else "OK",
            "source_file": source,
        }


def build_board_dataframe(
    root: str | Path,
    files: Optional[Iterable[Path]] = None,
    *,
    verbose: bool = False,
    read_segments: Optional[Callable[[Path], Iterable[Dict[str, Any]]]] = None,
) -> pd.DataFrame:
    cycles = {}
    conflicts = set()
    duplicates = 0
    paths = list(files) if files is not None else list_board_log_files(root)
    total = len(paths)
    started = last_report = monotonic()
    print(f"[PARSE] {MACHINE_ID}: scanning {total:,} log file(s)", flush=True)
    for index, path in enumerate(paths, start=1):
        now = monotonic()
        if verbose or total <= 20 or index in (1, total) or index % 100 == 0 or now - last_report >= 5:
            print(f"[PARSE] Processing {index:,}/{total:,}: {path} "
                  f"| unique scans so far={len(cycles):,} | elapsed={now - started:.1f}s", flush=True)
            last_report = now
        segments = parse_board_log(path, root) if read_segments is None else read_segments(path)
        for row in segments:
            start = row["start_ts"]
            previous = cycles.get(start)
            if previous is None:
                cycles[start] = row
                continue
            duplicates += 1
            for axis, timestamp in row["finishes"].items():
                existing = previous["finishes"].setdefault(axis, timestamp)
                if existing != timestamp:
                    conflicts.add(start)
            previous["sources"].update(row["sources"])
            row["sources"] = previous["sources"]
            row["finishes"] = previous["finishes"]
            serials = {previous["serial_number"], row["serial_number"]} - {None}
            serial_conflict = previous["serial_conflict"] or row["serial_conflict"] or len(serials) > 1
            if previous["end_ts"] is None and row["end_ts"] is not None:
                cycles[start] = row
            cycle = cycles[start]
            finishes = cycle["finishes"]
            if FINISHES == finishes.keys() and min(finishes.values()) >= start and max(finishes.values()) > start:
                cycle["end_ts"] = max(finishes.values())
            cycle["serial_conflict"] = serial_conflict
            cycle["serial_number"] = next(iter(serials)) if len(serials) == 1 and not serial_conflict else None
            if previous["result"] == "NG" or row["result"] == "NG":
                cycle["result"] = "NG"
    print(f"[PARSE] Finished processing {total:,} files. Summarizing {len(cycles):,} unique scans.", flush=True)
    rows = [row for start, row in sorted(cycles.items())
            if row["end_ts"] is not None and start not in conflicts]
    pending = sum(row["end_ts"] is None for row in cycles.values())
    serial_conflicts = sum(row["serial_conflict"] for row in cycles.values())
    print(f"[PARSE] complete={len(rows):,} duplicates={duplicates:,} incomplete={pending:,} "
          f"timing_conflicts={len(conflicts):,} serial_conflicts={serial_conflicts:,} "
          f"missing_serial={sum(row['serial_number'] is None for row in rows):,} | elapsed={monotonic() - started:.1f}s", flush=True)
    return pd.DataFrame(rows, columns=BOARD_COLUMNS + ["sources"])