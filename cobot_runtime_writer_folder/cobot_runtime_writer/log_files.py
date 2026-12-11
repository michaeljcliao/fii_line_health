from __future__ import annotations

import re
from pathlib import Path
from typing import List, Optional, Tuple

import pandas as pd

MONTH_DIR_RE = re.compile(r"^\d{4}_\d{2}$")
HOURLY_FILE_RE = re.compile(r"^(?P<y>\d{4})_(?P<m>\d{2})_(?P<d>\d{2})_(?P<h>\d{2})\.txt$", re.IGNORECASE)

def date_from_hourly_filename(path: Path) -> Optional[str]:
    """
    For filename like YYYY_MM_DD_HH.txt return "YYYY-MM-DD".
    """
    m = HOURLY_FILE_RE.match(path.name)
    if not m:
        return None
    return f"{m.group('y')}-{m.group('m')}-{m.group('d')}"

def datetime_from_hourly_filename(path: Path) -> Optional[pd.Timestamp]:
    match = HOURLY_FILE_RE.match(path.name)
    if not match:
        return None
    return pd.Timestamp(
        year=int(match.group("y")), month=int(match.group("m")),
        day=int(match.group("d")), hour=int(match.group("h")),
    )

def files_at_or_after_timestamp(files: List[Path], timestamp: Optional[pd.Timestamp]) -> List[Path]:
    if timestamp is None:
        return files
    cutoff_hour = pd.Timestamp(timestamp).floor("h")
    return [
        path for path in files
        if datetime_from_hourly_filename(path) is not None
        and datetime_from_hourly_filename(path) >= cutoff_hour
    ]

def list_hourly_log_files(root: str) -> List[Path]:
    """
    LOG_FOLDER/
      2026_01/
        2026_01_31_23.txt
      2026_02/
        2026_02_01_00.txt
        2026_02_01_01.txt
      ...

    We only read:
      - month folders matching YYYY_MM
      - files inside matching YYYY_MM_DD_HH.txt
    """
    base = Path(root)
    print(f"[DEBUG] Searching for hourly logs under: {base.resolve()}")
    if not base.exists() or not base.is_dir():
        raise RuntimeError(f"LOG_FOLDER not found or not a directory: {root}")

    # Accept the original YYYY_MM subfolders and also a matching hourly file
    # placed directly anywhere below the configured live-log root.
    files = sorted(
        f for f in base.rglob("*.txt") # recursively find all .txt files
        if f.is_file() and HOURLY_FILE_RE.match(f.name)
    )

    print(f"[DEBUG] Found {len(files):,} hourly log file(s).")
    return files

# Not used anywhere, can be used to detech changes by comparing file sizes
# or file modification times
# def _file_snapshot(files: List[Path], root: Path) -> Tuple[Tuple[str, int, int], ...]:
#     snapshot = []
#     for path in files:
#         stat = path.stat()
#         snapshot.append((str(path.relative_to(root)), stat.st_size, stat.st_mtime_ns))
#     return tuple(snapshot)