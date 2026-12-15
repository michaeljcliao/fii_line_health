from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import List

from .config import DATE_FOLDER_RE, LOG_FILENAME


def read_log(path: Path) -> List[str]:
    raw = path.read_bytes()
    for encoding in ("utf-8-sig", "utf-8", "gb18030", "cp1252"):
        try:
            return raw.decode(encoding).splitlines()
        except UnicodeDecodeError:
            pass
    raise UnicodeError(f"Could not decode {path}")


def list_board_log_files(root: str | Path) -> List[Path]:
    base = Path(root)
    if not base.is_dir():
        raise RuntimeError(f"LOG_FOLDER not found or not a directory: {base}")
    files = [p for p in base.rglob(LOG_FILENAME) if p.is_file()]
    files.sort(key=lambda p: (p.stat().st_mtime_ns, str(p).lower()))
    print(f"[DEBUG] Found {len(files):,} {LOG_FILENAME} file(s) below {base.resolve()}.")
    return files


def _date_from_folder(path: Path, root: str | Path) -> datetime:
    """Return the nearest YYYY-MM-DD ancestor date below LOG_FOLDER."""
    root = Path(root).resolve()
    current = path.parent.resolve()
    while True:
        match = DATE_FOLDER_RE.match(current.name)
        if match:
            return datetime.strptime(match.group("date"), "%Y-%m-%d")
        if current == root or root not in current.parents:
            break
        current = current.parent
    raise ValueError(f"No YYYY-MM-DD folder found between {path} and {root}")
