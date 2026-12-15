from __future__ import annotations

import pandas as pd

from .config import WAIT_IDLE_SECONDS


def _runtime_row(start, end, state, start_action, end_action):
    start, end = pd.Timestamp(start), pd.Timestamp(end)
    seconds = (end - start).total_seconds()
    return {"start_ts": start, "end_ts": end, "state": state, "duration_sec": seconds,
            "duration_min": seconds / 60, "start_action": start_action, "end_action": end_action}


def build_runtime_intervals(boards: pd.DataFrame) -> pd.DataFrame:
    """Merge board waits <100 s into RUN; waits >=100 s become IDLE."""
    columns = ["start_ts", "end_ts", "state", "duration_sec", "duration_min", "start_action", "end_action"]
    if boards.empty:
        return pd.DataFrame(columns=columns)
    rows, run_start, run_end = [], None, None
    for board in boards.sort_values(["start_ts", "end_ts"]).itertuples(index=False):
        start, end = pd.Timestamp(board.start_ts), pd.Timestamp(board.end_ts)
        if end <= start:
            continue
        if run_start is None:
            run_start, run_end = start, end
        elif (start - run_end).total_seconds() < WAIT_IDLE_SECONDS:
            run_end = max(run_end, end)
        else:
            rows += [_runtime_row(run_start, run_end, "RUN", "board_start", "board_end"),
                     _runtime_row(run_end, start, "IDLE", "board_end", "board_start")]
            run_start, run_end = start, end
    if run_start is not None:
        rows.append(_runtime_row(run_start, run_end, "RUN", "board_start", "board_end"))
    return pd.DataFrame(rows, columns=columns)