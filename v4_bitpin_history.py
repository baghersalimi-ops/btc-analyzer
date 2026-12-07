"""Auditable public Bitpin OHLCV history retrieval for V4 research.

This module is intentionally separate from backtest_v314.py. It records empty
request windows, malformed rows, out-of-window timestamps and raw duplicates
before normalization. It never authenticates, reads wallets or places orders.
"""
from __future__ import annotations

import time
from typing import Any

import pandas as pd
import requests

BASE_URL = "https://api.bitpin.org"
TIMEFRAME_SECONDS = {"5m": 300, "15m": 900, "1h": 3600}
OHLCV_COLUMNS = ["timestamp", "open", "high", "low", "close", "volume"]


class BitpinHistoryError(RuntimeError):
    """Raised when a history response cannot be safely interpreted."""


def _unwrap_rows(payload: Any) -> list:
    if isinstance(payload, dict):
        if isinstance(payload.get("results"), list):
            return payload["results"]
        if isinstance(payload.get("data"), list):
            return payload["data"]
        raise BitpinHistoryError("Unexpected candle response object: no list in results/data")
    if isinstance(payload, list):
        return payload
    raise BitpinHistoryError("Unexpected candle response type")


def _parse_row(row: Any) -> dict | None:
    try:
        if isinstance(row, dict):
            ts = row.get("timestamp", row.get("ts", row.get("time")))
            values = (
                ts, row.get("open"), row.get("high"), row.get("low"),
                row.get("close"), row.get("volume", 0),
            )
        elif isinstance(row, (list, tuple)) and len(row) >= 6:
            values = row[:6]
        else:
            return None
        if values[0] is None:
            return None
        ts_float = float(values[0])
        if not ts_float.is_integer():
            return None
        return {
            "timestamp": int(ts_float),
            "open": float(values[1]),
            "high": float(values[2]),
            "low": float(values[3]),
            "close": float(values[4]),
            "volume": float(values[5] or 0),
        }
    except (TypeError, ValueError, OverflowError):
        return None


def fetch_bitpin_history(
    resolution: str,
    start_ts: int,
    end_ts: int,
    *,
    symbol: str = "BTC_IRT",
    base_url: str = BASE_URL,
    max_candles_per_request: int = 10000,
    max_retries: int = 5,
    timeout: int = 30,
    sleep_seconds: float = 0.2,
    session: Any = requests,
) -> tuple[pd.DataFrame, dict]:
    """Fetch inclusive [start_ts, end_ts] windows and return rows plus audit.

    Bitpin's documented maximum is 10,000 candles/request. Windows are sized
    to contain at most that many aligned candle opens, including both ends.
    Empty windows are recorded rather than silently treated as normal.
    """
    if resolution not in TIMEFRAME_SECONDS:
        raise BitpinHistoryError(f"Unsupported resolution: {resolution}")
    if int(end_ts) < int(start_ts):
        raise BitpinHistoryError("end_ts must be >= start_ts")
    if not 1 <= int(max_candles_per_request) <= 10000:
        raise BitpinHistoryError("max_candles_per_request must be between 1 and 10000")
    if max_retries < 1:
        raise BitpinHistoryError("max_retries must be >= 1")

    step = TIMEFRAME_SECONDS[resolution]
    window_span = step * (max_candles_per_request - 1)
    cursor = int(start_ts)
    parsed_rows = []
    windows = []
    totals = {
        "request_count": 0,
        "raw_rows": 0,
        "parsed_rows": 0,
        "invalid_rows": 0,
        "out_of_window_rows": 0,
        "empty_request_windows": 0,
    }

    while cursor <= int(end_ts):
        window_end = min(int(end_ts), cursor + window_span)
        params = {
            "symbol": symbol,
            "from": cursor,
            "to": window_end,
            "res": resolution,
        }
        response = None
        last_error = None
        for attempt in range(1, max_retries + 1):
            totals["request_count"] += 1
            try:
                response = session.get(
                    f"{base_url.rstrip('/')}/api/v1/mkt/candles/",
                    params=params,
                    timeout=timeout,
                )
                response.raise_for_status()
                payload = response.json()
                rows = _unwrap_rows(payload)
                last_error = None
                break
            except (requests.RequestException, ValueError, BitpinHistoryError) as exc:
                last_error = exc
                if attempt == max_retries:
                    break
                time.sleep(min(8.0, 0.8 * (2 ** (attempt - 1))))

        if last_error is not None:
            raise BitpinHistoryError(
                f"{resolution} request failed for [{cursor}, {window_end}] "
                f"after {max_retries} attempts: {last_error}"
            ) from last_error

        raw_count = len(rows)
        totals["raw_rows"] += raw_count
        if raw_count > max_candles_per_request:
            raise BitpinHistoryError(
                f"{resolution} response exceeded requested safety cap: "
                f"{raw_count} > {max_candles_per_request}"
            )

        window_parsed = 0
        window_invalid = 0
        window_outside = 0
        timestamps = []
        for raw in rows:
            item = _parse_row(raw)
            if item is None:
                window_invalid += 1
                continue
            ts = item["timestamp"]
            if ts < cursor or ts > window_end:
                window_outside += 1
                continue
            parsed_rows.append(item)
            timestamps.append(ts)
            window_parsed += 1

        totals["parsed_rows"] += window_parsed
        totals["invalid_rows"] += window_invalid
        totals["out_of_window_rows"] += window_outside
        if raw_count == 0:
            totals["empty_request_windows"] += 1

        windows.append({
            "from": cursor,
            "to": window_end,
            "raw_rows": raw_count,
            "parsed_rows": window_parsed,
            "invalid_rows": window_invalid,
            "out_of_window_rows": window_outside,
            "empty": raw_count == 0,
            "min_timestamp": min(timestamps) if timestamps else None,
            "max_timestamp": max(timestamps) if timestamps else None,
        })

        if window_end >= int(end_ts):
            break
        cursor = window_end + step
        if sleep_seconds > 0:
            time.sleep(sleep_seconds)

    frame = pd.DataFrame(parsed_rows, columns=OHLCV_COLUMNS)
    if frame.empty:
        raise BitpinHistoryError(f"No valid {resolution} candles returned")

    raw_duplicate_rows = int(frame["timestamp"].duplicated(keep="first").sum())
    frame = frame.drop_duplicates("timestamp", keep="last").sort_values("timestamp")
    frame = frame.reset_index(drop=True)

    audit = {
        "symbol": symbol,
        "resolution": resolution,
        "requested_start_timestamp": int(start_ts),
        "requested_end_timestamp": int(end_ts),
        "max_candles_per_request": int(max_candles_per_request),
        **totals,
        "raw_duplicate_rows": raw_duplicate_rows,
        "unique_candles": int(len(frame)),
        "windows": windows,
    }
    return frame, audit
