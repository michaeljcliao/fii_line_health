from __future__ import annotations
from pathlib import Path
import pandas as pd

from .config import EXPORT_CSV_PATH

def export_runtimebylog_csv(df_intervals: pd.DataFrame, csv_path: str | Path = EXPORT_CSV_PATH) -> Path:
    output = Path(csv_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    df_intervals.to_csv(output, index=False, encoding="utf-8-sig", date_format="%Y-%m-%d %H:%M:%S")
    return output
