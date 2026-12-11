from __future__ import annotations
from pathlib import Path
import pandas as pd

from .config import EXPORT_CSV_PATH

def export_runtimebylog_csv(
    df_intervals: pd.DataFrame,
    csv_path: str | Path = EXPORT_CSV_PATH,
) -> Path:
    """Export runtime intervals to CSV and return the output path."""
    output_path = Path(csv_path)
    print(f"[DEBUG] Preparing to export {len(df_intervals):,} interval(s) to: {output_path.resolve()}")
    output_path.parent.mkdir(parents=True, exist_ok=True)

    cols = ["start_ts", "end_ts", "state", "duration_sec", "duration_min", "start_action", "end_action"]
    out = df_intervals.reindex(columns=cols).copy()

    if not out.empty:
        out["start_ts"] = pd.to_datetime(out["start_ts"])
        out["end_ts"] = pd.to_datetime(out["end_ts"])
        out["state"] = out["state"].astype(str)

    out.to_csv(output_path, index=False, encoding="utf-8-sig", date_format="%Y-%m-%d %H:%M:%S")
    print(f"Exported {len(out):,} rows to {output_path.resolve()}.")
    return output_path
