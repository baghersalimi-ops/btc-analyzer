"""Auditable public Binance Spot OHLCV history retrieval for V4 research.

Uses the public market-data-only REST endpoint. No API key, account access,
wallet access, or order endpoints are used.
"""
from __future__ import annotations

import time
from typing import Any

import pandas as pd
import requests

BASE_URL = "https://data-api.binance.vision"
INTERVALS = {"5m": ("5m", 300), "15m": ("15m", 900), "1h": ("1h", 3600)}
OHLCV_COLUMNS = ["timestamp", "open", "high", "low", "close", "volume"]


class BinanceHistoryError(RuntimeError):
    """Raised when a Binance history response cannot be safely interpreted."""


def _parse_row(row: Any) -> dict | None:
    try:
        if not isinstance(row, (list, tuple)) or len(row) < 7:
            return None
        open_ms = int(row[0])
        close_ms = int(row[6])
        if open_ms < 0 or close_ms < open_ms:
            return None
        return {
            "open_ms": open_ms,
            "close_ms": close_ms,
            "timestamp": open_ms // 1000,
            "open": float(row[1]),
            "high": float(row[2]),
            "low": float(row[3]),
            "close": float(row[4]),
            "volume": float(row[5]),
        }
    except (TypeError, ValueError, OverflowError):
        return None


def fetch_binance_spot_history(
    resolution: str,
    start_ts: int,
    end_ts: int,
    *,
    symbol: str = "BTCUSDT",
    base_url: str = BASE_URL,
    max_candles_per_request: int = 1000,
    max_retries: int = 5,
    timeout: int = 20,
    sleep_seconds: float = 0.1,
    session: Any = requests,
) -> tuple[pd.DataFrame, dict]:
    """Fetch fully closed Spot klines in [start_ts, end_ts] (Unix seconds).

    Binance timestamps are milliseconds. Pagination advances from the last
    returned candle open time plus one interval, avoiding inclusive-boundary
    overlap. The end bound is applied to candle close time as well as open time.
    """
    if resolution not in INTERVALS:
        raise BinanceHistoryError(f"Unsupported resolution: {resolution}")
    if int(end_ts) < int(start_ts):
        raise BinanceHistoryError("end_ts must be >= start_ts")
    if not 1 <= int(max_candles_per_request) <= 1000:
        raise BinanceHistoryError("max_candles_per_request must be between 1 and 1000")
    if max_retries < 1:
        raise BinanceHistoryError("max_retries must be >= 1")

    interval, step_seconds = INTERVALS[resolution]
    step_ms = step_seconds * 1000
    start_ms, end_ms = int(start_ts) * 1000, int(end_ts) * 1000
    cursor_ms = start_ms
    parsed_rows = []
    raw_timestamps = set()
    raw_duplicate_rows = 0
    totals = {
        "request_count": 0, "raw_rows": 0, "parsed_rows": 0,
        "invalid_rows": 0, "out_of_window_rows": 0,
        "empty_request_windows": 0,
    }
    pages = []

    while cursor_ms <= end_ms:
        params = {
            "symbol": symbol.upper(),
            "interval": interval,
            "startTime": cursor_ms,
            "endTime": end_ms,
            "limit": int(max_candles_per_request),
            "timeZone": "0",
        }
        payload = None
        last_error = None
        for attempt in range(1, max_retries + 1):
            totals["request_count"] += 1
            try:
                response = session.get(
                    f"{base_url.rstrip('/')}/api/v3/klines",
                    params=params,
                    timeout=timeout,
                )
                response.raise_for_status()
                payload = response.json()
                if not isinstance(payload, list):
                    raise BinanceHistoryError("Unexpected Binance klines response type")
                last_error = None
                break
            except (requests.RequestException, ValueError, BinanceHistoryError) as exc:
                last_error = exc
                if attempt == max_retries:
                    break
                time.sleep(min(8.0, 0.5 * (2 ** (attempt - 1))))

        if last_error is not None:
            raise BinanceHistoryError(
                f"{resolution} request failed from {cursor_ms} to {end_ms}: {last_error}"
            ) from last_error

        rows = payload
        raw_count = len(rows)
        totals["raw_rows"] += raw_count
        if raw_count > max_candles_per_request:
            raise BinanceHistoryError(
                f"{resolution} response exceeded safety cap: "
                f"{raw_count} > {max_candles_per_request}"
            )
        page_parsed = page_invalid = page_outside = 0
        parsed_page_timestamps = []

        for raw in rows:
            item = _parse_row(raw)
            if item is None:
                page_invalid += 1
                continue
            open_ms = item["open_ms"]
            if open_ms in raw_timestamps:
                raw_duplicate_rows += 1
            else:
                raw_timestamps.add(open_ms)

            if open_ms < start_ms or open_ms > end_ms or item["close_ms"] > end_ms:
                page_outside += 1
                continue
            parsed_rows.append(item)
            parsed_page_timestamps.append(open_ms)
            page_parsed += 1

        totals["parsed_rows"] += page_parsed
        totals["invalid_rows"] += page_invalid
        totals["out_of_window_rows"] += page_outside
        if raw_count == 0:
            totals["empty_request_windows"] += 1

        pages.append({
            "start_time_ms": cursor_ms,
            "end_time_ms": end_ms,
            "raw_rows": raw_count,
            "parsed_rows": page_parsed,
            "invalid_rows": page_invalid,
            "out_of_window_rows": page_outside,
            "empty": raw_count == 0,
            "min_open_time_ms": min(parsed_page_timestamps) if parsed_page_timestamps else None,
            "max_open_time_ms": max(parsed_page_timestamps) if parsed_page_timestamps else None,
        })

        if raw_count == 0 or raw_count < max_candles_per_request:
            break

        valid_open_times = [int(row[0]) for row in rows
                            if isinstance(row, (list, tuple)) and row]
        if not valid_open_times:
            raise BinanceHistoryError("Full page has no interpretable open timestamp")
        next_cursor = max(valid_open_times) + step_ms
        if next_cursor <= cursor_ms:
            raise BinanceHistoryError("Pagination made no forward progress")
        # A candle opening at next_cursor cannot be fully closed by end_ms
        # when its close timestamp would exceed the requested end bound.
        if next_cursor + step_ms - 1 > end_ms:
            break
        cursor_ms = next_cursor
        if sleep_seconds > 0:
            time.sleep(sleep_seconds)

    if not parsed_rows:
        raise BinanceHistoryError(f"No valid fully closed {resolution} candles returned")

    frame = pd.DataFrame(parsed_rows)
    frame = frame.drop(columns=["open_ms", "close_ms"])
    frame = frame[OHLCV_COLUMNS]
    duplicates_after_filter = int(frame["timestamp"].duplicated(keep="first").sum())
    frame = frame.drop_duplicates("timestamp", keep="last").sort_values("timestamp")
    frame = frame.reset_index(drop=True)

    audit = {
        "venue": "BINANCE_SPOT",
        "symbol": symbol.upper(),
        "resolution": resolution,
        "interval": interval,
        "timestamp_unit_from_api": "milliseconds",
        "timestamp_unit_in_frame": "seconds",
        "timestamp_kind": "open",
        "requested_start_timestamp": int(start_ts),
        "requested_end_timestamp": int(end_ts),
        "max_candles_per_request": int(max_candles_per_request),
        **totals,
        "raw_duplicate_rows": int(raw_duplicate_rows),
        "duplicate_rows_after_window_filter": duplicates_after_filter,
        "unique_candles": int(len(frame)),
        "pages": pages,
    }
    return frame, audit
