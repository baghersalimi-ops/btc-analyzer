#!/usr/bin/env python3
"""Read-only Bitpin OHLCV client for the V4 adapter.

Uses Bitpin's public candle endpoint only. No API key, wallet access, or trading.
Each returned candle set is explicitly labelled as Bitpin spot market data.
"""
from __future__ import annotations

import time
from typing import Any

import requests

BITPIN_BASE = "https://api.bitpin.org"
CANDLES_PATH = "/api/v1/mkt/candles/"
TIMEFRAME_SECONDS = {"1m": 60, "5m": 300, "15m": 900, "1h": 3600}
DEFAULT_LIMIT = 500
MAX_LIMIT = 1000
TIMEOUT = 20


class BitpinDataError(RuntimeError):
    """Raised when Bitpin returns an unusable candle response."""


def _unwrap_candles(payload: Any) -> list:
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        for key in ("results", "data"):
            value = payload.get(key)
            if isinstance(value, list):
                return value
    raise BitpinDataError("Unexpected Bitpin candle response envelope")


def _row_to_ohlcv(item: Any) -> list:
    try:
        if isinstance(item, dict):
            timestamp = item.get("timestamp", item.get("ts", item.get("time")))
            opening = item.get("open", item.get("o"))
            high = item.get("high", item.get("h"))
            low = item.get("low", item.get("l"))
            close = item.get("close", item.get("c"))
            volume = item.get("volume", item.get("vol", item.get("v", 0)))
        elif isinstance(item, (list, tuple)) and len(item) >= 6:
            timestamp, opening, high, low, close, volume = item[:6]
        else:
            raise ValueError("Unsupported candle row")
        if timestamp is None:
            raise ValueError("Missing candle timestamp")
        return [float(timestamp), float(opening), float(high), float(low),
                float(close), float(volume)]
    except (TypeError, ValueError, OverflowError) as exc:
        raise BitpinDataError(f"Malformed Bitpin candle row: {exc}") from exc


def fetch_bitpin_candles(
    symbol: str,
    timeframe: str,
    limit: int = DEFAULT_LIMIT,
    *,
    session: Any = requests,
    now: int | None = None,
    timeout: int = TIMEOUT,
) -> list[list[float]]:
    """Fetch one timeframe; output [ts, open, high, low, close, volume] rows."""
    if timeframe not in TIMEFRAME_SECONDS:
        raise ValueError(f"Unsupported Bitpin timeframe: {timeframe}")
    if not isinstance(limit, int) or limit < 1 or limit > MAX_LIMIT:
        raise ValueError(f"limit must be between 1 and {MAX_LIMIT}")
    end = int(time.time()) if now is None else int(now)
    start = end - limit * TIMEFRAME_SECONDS[timeframe]
    params = {
        "symbol": str(symbol).upper(),
        "from": start,
        "to": end,
        "res": timeframe,
    }
    url = f"{BITPIN_BASE}{CANDLES_PATH}"
    response = session.get(url, params=params, timeout=timeout)
    response.raise_for_status()
    payload = response.json()
    raw_rows = _unwrap_candles(payload)
    rows = []
    for item in raw_rows:
        try:
            rows.append(_row_to_ohlcv(item))
        except BitpinDataError:
            # Ignore malformed individual rows, but fail if the response
            # contains no usable OHLCV rows at all.
            continue
    rows.sort(key=lambda row: row[0])
    deduplicated = {}
    for row in rows:
        deduplicated[row[0]] = row
    result = [deduplicated[key] for key in sorted(deduplicated)]
    if not result:
        raise BitpinDataError(f"Bitpin returned no usable candles for {symbol} {timeframe}")
    return result


def fetch_bitpin_symbol(
    symbol: str,
    limit: int = DEFAULT_LIMIT,
    *,
    session: Any = requests,
    now: int | None = None,
) -> dict:
    """Fetch the four V3.14 timeframes sequentially and retain source metadata."""
    candles = {}
    for timeframe in TIMEFRAME_SECONDS:
        candles[timeframe] = fetch_bitpin_candles(
            symbol, timeframe, limit, session=session, now=now
        )
    return {
        "venue": "BITPIN",
        "market_type": "SPOT",
        "symbol": str(symbol).upper(),
        "quote_currency": "IRT" if str(symbol).upper().endswith("_IRT") else None,
        "source": "Bitpin public /api/v1/mkt/candles/",
        "timeframes": candles,
        "candle_counts": {tf: len(rows) for tf, rows in candles.items()},
        "execution_enabled": False,
    }
