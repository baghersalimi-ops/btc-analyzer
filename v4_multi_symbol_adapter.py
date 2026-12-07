#!/usr/bin/env python3
"""V4 multi-symbol adapter around the frozen V3.14 analysis engine.

This module accepts venue-specific OHLCV candles and invokes the existing
V3.14 analysis/route functions without editing btc_analyzer.py. It performs
no network requests, account access, position sizing, or order placement.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import math
import pandas as pd

REQUIRED_TIMEFRAMES = ("1m", "5m", "15m", "1h")
MIN_CANDLES = 220
OHLCV_COLUMNS = ["ts", "open", "high", "low", "close", "volume"]


class CandleValidationError(ValueError):
    """Raised when venue candles cannot safely enter the V3.14 engine."""


def normalize_ohlcv(candles: Any) -> pd.DataFrame:
    """Normalize list/dict/DataFrame OHLCV into V3.14's six-column format."""
    if isinstance(candles, pd.DataFrame):
        frame = candles.copy()
        aliases = {
            "timestamp": "ts", "time": "ts", "datetime": "ts",
            "o": "open", "h": "high", "l": "low", "c": "close", "v": "volume",
        }
        frame = frame.rename(columns={k: v for k, v in aliases.items() if k in frame.columns})
        if "ts" not in frame.columns and frame.index.name in ("ts", "timestamp", "time"):
            frame = frame.reset_index().rename(columns={frame.index.name: "ts"})
        missing = [name for name in OHLCV_COLUMNS if name not in frame.columns]
        if missing:
            raise CandleValidationError(f"Missing OHLCV columns: {', '.join(missing)}")
        frame = frame[OHLCV_COLUMNS]
    else:
        if not isinstance(candles, (list, tuple)):
            raise CandleValidationError("Candles must be a DataFrame or a list of rows")
        rows = []
        for item in candles:
            if isinstance(item, dict):
                row = {
                    "ts": item.get("ts", item.get("timestamp", item.get("time"))),
                    "open": item.get("open", item.get("o")),
                    "high": item.get("high", item.get("h")),
                    "low": item.get("low", item.get("l")),
                    "close": item.get("close", item.get("c")),
                    "volume": item.get("volume", item.get("vol", item.get("v", 0))),
                }
            elif isinstance(item, (list, tuple)) and len(item) >= 6:
                row = dict(zip(OHLCV_COLUMNS, item[:6]))
            else:
                continue
            rows.append(row)
        frame = pd.DataFrame(rows, columns=OHLCV_COLUMNS)

    if frame.empty:
        raise CandleValidationError("No usable candles")
    for column in OHLCV_COLUMNS:
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    frame = frame.replace([float("inf"), float("-inf")], float("nan"))
    frame = frame.dropna(subset=OHLCV_COLUMNS)
    if frame.empty:
        raise CandleValidationError("No candles with complete numeric OHLCV values")
    frame = frame.drop_duplicates("ts", keep="last").sort_values("ts").reset_index(drop=True)

    for column in ("open", "high", "low", "close"):
        if (frame[column] <= 0).any():
            raise CandleValidationError(f"{column} contains a non-positive price")
    if (frame["volume"] < 0).any():
        raise CandleValidationError("volume contains a negative value")
    if (frame["high"] < frame[["open", "close", "low"]].max(axis=1)).any():
        raise CandleValidationError("OHLC integrity failure: high is below another candle price")
    if (frame["low"] > frame[["open", "close", "high"]].min(axis=1)).any():
        raise CandleValidationError("OHLC integrity failure: low is above another candle price")
    if len(frame) < MIN_CANDLES:
        raise CandleValidationError(
            f"Insufficient history: {len(frame)} candles; at least {MIN_CANDLES} required"
        )
    return frame


def _trade_plan_for_route(route: str, entry_state: dict,
                          retest_plan: dict, pullback_plan: dict) -> dict | None:
    if route == "BREAKOUT" and entry_state.get("state") == "ENTRY READY":
        return {
            "state": "ENTRY READY",
            "entry": entry_state.get("entry_price"),
            "stop_loss": entry_state.get("long_sl"),
            "tp1": entry_state.get("long_tp1"),
            "tp2": entry_state.get("long_tp2"),
            "rr_tp1": entry_state.get("long_rr_tp1"),
            "rr_tp2": entry_state.get("long_rr_tp2"),
        }
    if route == "RETEST" and retest_plan.get("entry") is not None:
        return retest_plan
    if route == "PULLBACK" and pullback_plan.get("entry") is not None:
        return pullback_plan
    return None


def analyze_bitpin_symbol(
    symbol: str = "BTC_IRT",
    limit: int = 500,
    engine: Any | None = None,
    session: Any = None,
) -> dict:
    """Fetch Bitpin's four public candle sets and run the unchanged V3.14 adapter."""
    from v4_bitpin_data import fetch_bitpin_symbol

    kwargs = {"symbol": symbol, "limit": limit}
    if session is not None:
        kwargs["session"] = session
    market_data = fetch_bitpin_symbol(**kwargs)
    result = analyze_symbol_candles(
        symbol=market_data["symbol"],
        venue=market_data["venue"],
        market_type=market_data["market_type"],
        candles_by_timeframe=market_data["timeframes"],
        engine=engine,
    )
    result["data_source"] = market_data["source"]
    result["quote_currency"] = market_data["quote_currency"]
    result["candle_counts"] = market_data["candle_counts"]
    return result


def analyze_symbol_candles(
    symbol: str,
    venue: str,
    market_type: str,
    candles_by_timeframe: dict[str, Any],
    engine: Any | None = None,
) -> dict:
    """Run the unchanged V3.14 analysis pipeline on one venue/symbol dataset."""
    if engine is None:
        import btc_analyzer as engine

    missing = [tf for tf in REQUIRED_TIMEFRAMES if tf not in candles_by_timeframe]
    if missing:
        raise CandleValidationError(f"Missing required timeframes: {', '.join(missing)}")

    results = {}
    candle_counts = {}
    for timeframe in REQUIRED_TIMEFRAMES:
        frame = normalize_ohlcv(candles_by_timeframe[timeframe])
        candle_counts[timeframe] = len(frame)
        enriched = engine.calculate_indicators(frame.copy())
        results[timeframe] = engine.analyze_timeframe(enriched, timeframe)

    # Reuse the V3.14 decision and route functions; no strategy thresholds are
    # duplicated or modified in this adapter.
    market_decision = engine.final_decision(results)
    directional_setup = engine.trade_setup_engine(results)
    entry_state = engine.entry_state_engine(results)
    pullback_entry = engine.pullback_entry_engine(results)
    pullback_plan = engine.pullback_trade_plan_engine(results)
    retest_plan = engine.retest_trade_plan_engine(results)
    route_decision = engine.route_priority_engine(results, entry_state, pullback_entry)

    plan = _trade_plan_for_route(
        route_decision.get("route", "WAIT"),
        entry_state,
        retest_plan,
        pullback_plan,
    )
    final_route = engine.final_route_engine(route_decision, plan)

    # V3.14 currently has a long-oriented route arbiter. The separate
    # directional setup is exposed for SHORT research, never mislabeled as
    # an executable/route-approved short.
    short_candidate = directional_setup.get("plan") in ("SHORT READY", "SHORT WATCH")
    return {
        "schema_version": "v4.adapter.0.1",
        "symbol": str(symbol).upper(),
        "venue": str(venue).upper(),
        "market_type": str(market_type).upper(),
        "source_timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "candle_counts": candle_counts,
        "timeframes": results,
        "market_decision": market_decision,
        "directional_setup": directional_setup,
        "short_research_candidate": short_candidate,
        "entry_state": entry_state,
        "pullback_entry": pullback_entry,
        "retest_trade_plan": retest_plan,
        "pullback_trade_plan": pullback_plan,
        "route_decision": route_decision,
        "trade_plan": plan,
        "final_route": final_route,
        "execution_enabled": False,
        "position_sizing_performed": False,
    }
