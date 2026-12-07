"""Time-safe historical candle alignment for V4 research.

Bitpin candle timestamps are treated as candle OPEN timestamps by default.
A candle is usable only after its full interval has elapsed. The module is
pure/data-only: it does not fetch data, change V3.14 logic, size positions,
or place orders.
"""
from __future__ import annotations

from typing import Mapping

import pandas as pd

TIMEFRAME_SECONDS = {"1m": 60, "5m": 300, "15m": 900, "1h": 3600}
TIMESTAMP_OPEN = "open"
TIMESTAMP_CLOSE = "close"
REQUIRED_TIMEFRAMES = ("5m", "15m", "1h")


class HistoricalDataError(ValueError):
    """Raised when historical candles cannot be aligned safely."""


def normalize_history(frame: pd.DataFrame) -> pd.DataFrame:
    """Return a sorted, unique OHLCV frame with integer-second timestamps."""
    if not isinstance(frame, pd.DataFrame):
        raise HistoricalDataError("Each timeframe must be a pandas DataFrame")
    aliases = {"ts": "timestamp", "time": "timestamp"}
    out = frame.rename(columns={k: v for k, v in aliases.items() if k in frame.columns}).copy()
    required = ["timestamp", "open", "high", "low", "close", "volume"]
    missing = [name for name in required if name not in out.columns]
    if missing:
        raise HistoricalDataError("Missing columns: " + ", ".join(missing))
    for name in required:
        out[name] = pd.to_numeric(out[name], errors="coerce")
    out = out.dropna(subset=required)
    if out.empty:
        raise HistoricalDataError("No complete numeric OHLCV rows")
    out["timestamp"] = out["timestamp"].astype("int64")
    out = out.drop_duplicates("timestamp", keep="last").sort_values("timestamp")
    out = out.reset_index(drop=True)
    if (out[["open", "high", "low", "close"]] <= 0).any().any():
        raise HistoricalDataError("OHLC prices must be positive")
    if (out["volume"] < 0).any():
        raise HistoricalDataError("Volume must not be negative")
    if (out["high"] < out[["open", "close", "low"]].max(axis=1)).any():
        raise HistoricalDataError("OHLC integrity failure: high is too low")
    if (out["low"] > out[["open", "close", "high"]].min(axis=1)).any():
        raise HistoricalDataError("OHLC integrity failure: low is too high")
    return out


def closed_candles_as_of(
    frame: pd.DataFrame,
    timeframe: str,
    decision_ts: int,
    *,
    timestamp_kind: str = TIMESTAMP_OPEN,
) -> pd.DataFrame:
    """Select only candles fully closed at decision_ts (Unix seconds).

    For open-time timestamps, timestamp + timeframe duration must be <= the
    decision time. For close-time timestamps, timestamp itself must be <= it.
    """
    if timeframe not in TIMEFRAME_SECONDS:
        raise HistoricalDataError(f"Unsupported timeframe: {timeframe}")
    if timestamp_kind not in (TIMESTAMP_OPEN, TIMESTAMP_CLOSE):
        raise HistoricalDataError("timestamp_kind must be 'open' or 'close'")
    out = normalize_history(frame)
    duration = TIMEFRAME_SECONDS[timeframe]
    latest_allowed = int(decision_ts) - duration if timestamp_kind == TIMESTAMP_OPEN else int(decision_ts)
    return out.loc[out["timestamp"] <= latest_allowed].reset_index(drop=True)


def decision_times(
    base_frame: pd.DataFrame,
    timeframe: str = "5m",
    *,
    timestamp_kind: str = TIMESTAMP_OPEN,
) -> list[int]:
    """Return decision instants at which each base candle is fully closed."""
    if timeframe not in TIMEFRAME_SECONDS:
        raise HistoricalDataError(f"Unsupported timeframe: {timeframe}")
    if timestamp_kind not in (TIMESTAMP_OPEN, TIMESTAMP_CLOSE):
        raise HistoricalDataError("timestamp_kind must be 'open' or 'close'")
    out = normalize_history(base_frame)
    shift = TIMEFRAME_SECONDS[timeframe] if timestamp_kind == TIMESTAMP_OPEN else 0
    return [int(ts) + shift for ts in out["timestamp"].tolist()]


def align_closed_history(
    frames: Mapping[str, pd.DataFrame],
    decision_ts: int,
    *,
    timeframes: tuple[str, ...] = REQUIRED_TIMEFRAMES,
    timestamp_kind: str = TIMESTAMP_OPEN,
) -> dict[str, pd.DataFrame]:
    """Align the latest fully closed history for each timeframe."""
    missing = [tf for tf in timeframes if tf not in frames]
    if missing:
        raise HistoricalDataError("Missing timeframes: " + ", ".join(missing))
    aligned = {
        tf: closed_candles_as_of(
            frames[tf], tf, decision_ts, timestamp_kind=timestamp_kind
        )
        for tf in timeframes
    }
    for tf, history in aligned.items():
        if history.empty:
            raise HistoricalDataError(f"No fully closed {tf} candle at decision time")
        last_ts = int(history["timestamp"].iloc[-1])
        close_ts = last_ts + TIMEFRAME_SECONDS[tf] if timestamp_kind == TIMESTAMP_OPEN else last_ts
        if close_ts > int(decision_ts):
            raise HistoricalDataError(f"Look-ahead detected in {tf} alignment")
    return aligned


def next_base_candle(
    base_frame: pd.DataFrame,
    decision_ts: int,
    *,
    timeframe: str = "5m",
    timestamp_kind: str = TIMESTAMP_OPEN,
):
    """Return the first base candle that starts at/after the decision instant."""
    if timestamp_kind != TIMESTAMP_OPEN:
        raise HistoricalDataError("Next-candle execution requires open-time timestamps")
    if timeframe not in TIMEFRAME_SECONDS:
        raise HistoricalDataError(f"Unsupported timeframe: {timeframe}")
    out = normalize_history(base_frame)
    rows = out.loc[out["timestamp"] >= int(decision_ts)]
    if rows.empty:
        return None
    return rows.iloc[0].to_dict()
