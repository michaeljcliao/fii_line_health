from __future__ import annotations
from typing import Any, Dict, List, Optional
import pandas as pd

from .config import FINAL_END_MINUTES

def _coalesce_adjacent_same_state(df_intervals: pd.DataFrame) -> pd.DataFrame:
    if df_intervals.empty:
        return df_intervals

    # When multiple rows have identical values in the sorted column, 
    # 'mergesort' guarantees they remain in their exact original relative order
    df = df_intervals.sort_values(["start_ts", "end_ts"], kind="mergesort").reset_index(drop=True)

    def _is_run(s) -> bool:
        return isinstance(s, str) and s.strip().upper() == "RUN"

    def _is_idle(s) -> bool:
        return isinstance(s, str) and s.strip().upper() == "IDLE"

    def _ts(x) -> pd.Timestamp:
        return pd.Timestamp(x)

    def _dur_sec(r: dict) -> float:
        v = r.get("duration_sec", None)
        if v is None or (isinstance(v, float) and pd.isna(v)):
            return float((_ts(r["end_ts"]) - _ts(r["start_ts"])).total_seconds())
        return float(v)

    out_rows = []
    cur = df.loc[0].to_dict()

    for i in range(1, len(df)):
        nxt = df.loc[i].to_dict()

        # 1) If cur is short IDLE (<100s) and previous kept is RUN and nxt is RUN and contiguous:
        #    drop cur and merge prev RUN with nxt RUN.
        if _is_idle(cur.get("state")) and _dur_sec(cur) < 100.0:
            if (
                out_rows
                and _is_run(out_rows[-1].get("state"))
                and _is_run(nxt.get("state"))
                and _ts(out_rows[-1]["end_ts"]) == _ts(cur["start_ts"])
                and _ts(cur["end_ts"]) == _ts(nxt["start_ts"])
            ):
                prev = out_rows[-1]
                prev["end_ts"] = nxt["end_ts"]
                prev["duration_sec"] = (_ts(prev["end_ts"]) - _ts(prev["start_ts"])).total_seconds()
                prev["duration_min"] = prev["duration_sec"] / 60.0
                prev["end_action"] = nxt.get("end_action", prev.get("end_action"))
                # IMPORTANT: we consumed nxt into prev, so set cur to prev and continue
                cur = prev
                continue

        # 2) Original coalesce: if same state and exactly adjacent, merge into cur
        if nxt.get("state") == cur.get("state") and _ts(cur["end_ts"]) == _ts(nxt["start_ts"]):
            cur["end_ts"] = nxt["end_ts"]
            cur["duration_sec"] = (_ts(cur["end_ts"]) - _ts(cur["start_ts"])).total_seconds()
            cur["duration_min"] = cur["duration_sec"] / 60.0
            cur["end_action"] = nxt.get("end_action", cur.get("end_action"))
        else:
            # finalize cur, move on
            out_rows.append(cur)
            cur = nxt

    out_rows.append(cur)

    # Optional safety: remove exact duplicate consecutive rows (same start/end/state)
    # (Shouldn't happen now, but harmless insurance.)
    cleaned = []
    for r in out_rows:
        if cleaned and r.get("state") == cleaned[-1].get("state") and _ts(r["start_ts"]) == _ts(cleaned[-1]["start_ts"]) and _ts(r["end_ts"]) == _ts(cleaned[-1]["end_ts"]):
            continue
        cleaned.append(r)

    return pd.DataFrame(cleaned)

def build_state_intervals_from_events(df_events: pd.DataFrame, end_time: Optional[pd.Timestamp]) -> pd.DataFrame:
    if df_events.empty:
        print("[DEBUG] Cannot build intervals: event DataFrame is empty.")
        return pd.DataFrame(columns=[
            "start_ts", "end_ts", "state", "duration_sec", "duration_min",
            "start_action", "end_action"
        ])

    df = df_events.copy()
    df["timestamp"] = pd.to_datetime(df["timestamp"])
    df = df.sort_values("timestamp", kind="mergesort").reset_index(drop=True)

    mode = "RUN"  # RUN / STOP / IDLE
    mode_before_large_gap: Optional[str] = None
    rows = []
    n = len(df)

    if end_time is not None:
        end_time = pd.to_datetime(end_time)

    for i in range(n - 1):
        t = df.loc[i, "timestamp"]
        action = str(df.loc[i, "action_name"])

        if action == "large_time_gap":
            mode_before_large_gap = mode
            mode = "IDLE"
        elif action == "large_time_gap_end":
            if mode_before_large_gap is not None:
                mode = mode_before_large_gap
                mode_before_large_gap = None
        elif action == "machine_stop":
            mode = "STOP"
        elif action == "operator_action" and mode == "STOP":
            mode = "IDLE"
        elif action == "product_enter" and mode == "IDLE":
            mode = "RUN"
        elif action == "product_discharge" or action == "disk_free_space" and mode == "RUN":
            mode = "IDLE"

        t_next = df.loc[i + 1, "timestamp"]
        dur = (t_next - t).total_seconds()
        if dur > 0:
            rows.append({
                "start_ts": t,
                "end_ts": t_next,
                "state": mode,
                "duration_sec": dur,
                "duration_min": dur / 60.0,
                "start_action": action,
                "end_action": str(df.loc[i + 1, "action_name"]),
            })

    # final tail interval to end_time (last event + 10 minutes)
    if end_time is not None and n >= 1:
        t_last = df.loc[n - 1, "timestamp"]
        action_last = str(df.loc[n - 1, "action_name"])

        if action_last == "large_time_gap":
            mode_before_large_gap = mode
            mode = "IDLE"
        elif action_last == "large_time_gap_end":
            if mode_before_large_gap is not None:
                mode = mode_before_large_gap
                mode_before_large_gap = None
        elif action_last == "machine_stop":
            mode = "STOP"
        elif action_last == "operator_action" and mode == "STOP":
            mode = "IDLE"
        elif action_last == "product_enter" and mode == "IDLE":
            mode = "RUN"

        dur = (end_time - t_last).total_seconds()
        if dur > 0:
            rows.append({
                "start_ts": t_last,
                "end_ts": end_time,
                "state": mode,
                "duration_sec": dur,
                "duration_min": dur / 60.0,
                "start_action": action_last,
                "end_action": "__END__",
            })

    df_intervals = pd.DataFrame(rows)
    before_coalesce = len(df_intervals)
    df_intervals = _coalesce_adjacent_same_state(df_intervals)
    state_counts = df_intervals["state"].value_counts().to_dict() if not df_intervals.empty else {}
    print(
        f"[DEBUG] Built {before_coalesce:,} raw interval(s); "
        f"{len(df_intervals):,} remain after coalescing. States: {state_counts}"
    )
    return df_intervals

# this class is created once in each run_once() call, it remembers enough info
# that cross batch boundaries of parsed log events
class StreamingStateBuilder:
    def __init__(self):
        self.mode = "RUN"
        self.mode_before_large_gap: Optional[str] = None
        self.previous: Optional[Dict[str, Any]] = None
        # intervals that are still eligible for merging
        self.interval_buffer = pd.DataFrame() 

    def _finalize_rows(self,
                       rows: List[Dict[str, Any]],
                       finish: bool = False) -> pd.DataFrame:
        incoming = pd.DataFrame(rows)
        combined = pd.concat([self.interval_buffer, incoming], ignore_index=True)
        if combined.empty:
            return combined
        combined = _coalesce_adjacent_same_state(combined)
        # finish=False is the default, keeping the last two intervals in the buffer
        if finish:
            self.interval_buffer = pd.DataFrame()
            return combined
        keep = min(2, len(combined))
        self.interval_buffer = combined.tail(keep).copy()
        return combined.iloc[:-keep].copy() if len(combined) > keep else pd.DataFrame(columns=combined.columns)

    def add_events(self, events: List[Dict[str, Any]]) -> pd.DataFrame:
        rows = []
        for event in events:
            event = dict(event)
            event["timestamp"] = pd.Timestamp(event["timestamp"])
            if self.previous is None:
                self.previous = event
                continue
            previous_ts = pd.Timestamp(self.previous["timestamp"])
            # the previous event is the interval start, so its action determines the state
            action = str(self.previous.get("action_name") or "")
            if action == "large_time_gap":
                self.mode_before_large_gap = self.mode
                self.mode = "IDLE"
            elif action == "large_time_gap_end":
                if self.mode_before_large_gap is not None:
                    self.mode = self.mode_before_large_gap
                    self.mode_before_large_gap = None
            elif action == "machine_stop":
                self.mode = "STOP"
            elif action == "operator_action" and self.mode == "STOP":
                self.mode = "IDLE"
            elif action == "product_enter" and self.mode == "IDLE":
                self.mode = "RUN"
            elif action == "product_discharge" or (action == "disk_free_space" and self.mode == "RUN"):
                self.mode = "IDLE"
            # The current event gives the interval its end time.
            duration = (event["timestamp"] - previous_ts).total_seconds()
            if duration > 0:
                rows.append({
                    "start_ts": previous_ts, "end_ts": event["timestamp"],
                    "state": self.mode, "duration_sec": duration,
                    "duration_min": duration / 60.0, "start_action": action,
                    "end_action": str(event.get("action_name") or ""),
                })
            self.previous = event
        return self._finalize_rows(rows) # finish=False by default

    def finish(self) -> pd.DataFrame:
        if self.previous is None:
            return pd.DataFrame()
        previous_ts = pd.Timestamp(self.previous["timestamp"])
        end_ts = previous_ts + pd.Timedelta(minutes=FINAL_END_MINUTES)
        action = str(self.previous.get("action_name") or "")
        if action == "large_time_gap":
            self.mode_before_large_gap = self.mode
            self.mode = "IDLE"
        elif action == "large_time_gap_end":
            if self.mode_before_large_gap is not None:
                self.mode = self.mode_before_large_gap
                self.mode_before_large_gap = None
        elif action == "machine_stop":
            self.mode = "STOP"
        elif action == "operator_action" and self.mode == "STOP":
            self.mode = "IDLE"
        elif action == "product_enter" and self.mode == "IDLE":
            self.mode = "RUN"
        tail = {
            "start_ts": previous_ts,
            "end_ts": end_ts,
            "state": self.mode, "duration_sec": FINAL_END_MINUTES * 60.0,
            "duration_min": float(FINAL_END_MINUTES), "start_action": action,
            "end_action": "__END__",
        }
        return self._finalize_rows([tail], finish=True) # finishing event