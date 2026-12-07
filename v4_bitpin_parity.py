#!/usr/bin/env python3
"""Live Bitpin parity gate: direct core-engine path vs V4 adapter on one snapshot.

Fetches OHLCV exactly once per timeframe. Both analysis paths consume the same
in-memory snapshot; no credentials, wallet access, sizing, or order placement.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

import btc_analyzer as engine
from v4_bitpin_data import fetch_bitpin_symbol
from v4_multi_symbol_adapter import (
    REQUIRED_TIMEFRAMES,
    analyze_symbol_candles,
    normalize_ohlcv,
)

OHLCV_COLUMNS = ["ts", "open", "high", "low", "close", "volume"]
INDICATOR_COLUMNS = [
    "ema20", "ema50", "ema200", "rsi", "macd", "macd_signal",
    "atr", "volume_avg20",
]
FLOAT_RTOL = 1e-12
FLOAT_ATOL = 1e-12


def _direct_trade_plan(route: str, entry_state: dict,
                       retest_plan: dict, pullback_plan: dict) -> dict | None:
    """Independently reproduce the V3.14 route-to-plan selection."""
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


def direct_engine_path(snapshot: dict) -> tuple[dict, dict]:
    """Run core V3.14 functions directly, without calling the V4 adapter."""
    results: dict[str, dict] = {}
    enriched_frames: dict[str, pd.DataFrame] = {}

    for timeframe in REQUIRED_TIMEFRAMES:
        rows = snapshot["timeframes"][timeframe]
        frame = pd.DataFrame(rows, columns=OHLCV_COLUMNS)
        # Match the original btc_analyzer.get_candles ordering/dedup behavior.
        frame = (
            frame.drop_duplicates("ts")
                 .sort_values("ts")
                 .reset_index(drop=True)
        )
        enriched = engine.calculate_indicators(frame.copy())
        enriched_frames[timeframe] = enriched
        results[timeframe] = engine.analyze_timeframe(enriched, timeframe)

    market_decision = engine.final_decision(results)
    directional_setup = engine.trade_setup_engine(results)
    entry_state = engine.entry_state_engine(results)
    pullback_entry = engine.pullback_entry_engine(results)
    pullback_plan = engine.pullback_trade_plan_engine(results)
    retest_plan = engine.retest_trade_plan_engine(results)
    route_decision = engine.route_priority_engine(
        results, entry_state, pullback_entry
    )
    trade_plan = _direct_trade_plan(
        route_decision.get("route", "WAIT"),
        entry_state,
        retest_plan,
        pullback_plan,
    )
    final_route = engine.final_route_engine(route_decision, trade_plan)

    analysis = {
        "timeframes": results,
        "market_decision": market_decision,
        "directional_setup": directional_setup,
        "entry_state": entry_state,
        "pullback_entry": pullback_entry,
        "retest_trade_plan": retest_plan,
        "pullback_trade_plan": pullback_plan,
        "route_decision": route_decision,
        "trade_plan": trade_plan,
        "final_route": final_route,
    }
    return analysis, enriched_frames


def _as_builtin(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): _as_builtin(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_as_builtin(v) for v in value]
    if isinstance(value, np.generic):
        return _as_builtin(value.item())
    if isinstance(value, float) and math.isnan(value):
        return None
    if value is pd.NA:
        return None
    return value


def _compare(left: Any, right: Any, path: str = "$",
             diffs: list | None = None) -> list:
    if diffs is None:
        diffs = []
    if isinstance(left, dict) and isinstance(right, dict):
        keys = sorted(set(left) | set(right))
        for key in keys:
            if key not in left or key not in right:
                diffs.append({"path": f"{path}.{key}", "left": key in left,
                              "right": key in right, "reason": "KEY_MISMATCH"})
            else:
                _compare(left[key], right[key], f"{path}.{key}", diffs)
        return diffs
    if isinstance(left, (list, tuple)) and isinstance(right, (list, tuple)):
        if len(left) != len(right):
            diffs.append({"path": path, "left_len": len(left),
                          "right_len": len(right), "reason": "LENGTH_MISMATCH"})
            return diffs
        for index, (a, b) in enumerate(zip(left, right)):
            _compare(a, b, f"{path}[{index}]", diffs)
        return diffs
    if isinstance(left, (int, float, np.number)) and isinstance(right, (int, float, np.number)):
        a, b = float(left), float(right)
        if math.isnan(a) and math.isnan(b):
            return diffs
        if not math.isclose(a, b, rel_tol=FLOAT_RTOL, abs_tol=FLOAT_ATOL):
            diffs.append({"path": path, "left": a, "right": b,
                          "reason": "NUMERIC_MISMATCH"})
        return diffs
    if left != right:
        diffs.append({"path": path, "left": repr(left), "right": repr(right),
                      "reason": "VALUE_MISMATCH"})
    return diffs


def _sha256(path: str) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def run_parity(symbol: str = "BTC_IRT", limit: int = 500,
               report_path: str = "bitpin_parity_report.json",
               snapshot_path: str = "bitpin_candle_snapshot.json") -> dict:
    # Critical: this is the ONLY live fetch. Both paths below reuse this object.
    snapshot_end_timestamp = int(time.time())
    snapshot = fetch_bitpin_symbol(
        symbol=symbol, limit=limit, now=snapshot_end_timestamp
    )
    direct, direct_frames = direct_engine_path(snapshot)
    adapted = analyze_symbol_candles(
        symbol=snapshot["symbol"],
        venue=snapshot["venue"],
        market_type=snapshot["market_type"],
        candles_by_timeframe=snapshot["timeframes"],
        engine=engine,
    )

    adapter_analysis = {
        "timeframes": adapted["timeframes"],
        "market_decision": adapted["market_decision"],
        "directional_setup": adapted["directional_setup"],
        "entry_state": adapted["entry_state"],
        "pullback_entry": adapted["pullback_entry"],
        "retest_trade_plan": adapted["retest_trade_plan"],
        "pullback_trade_plan": adapted["pullback_trade_plan"],
        "route_decision": adapted["route_decision"],
        "trade_plan": adapted["trade_plan"],
        "final_route": adapted["final_route"],
    }

    differences = _compare(
        _as_builtin(direct), _as_builtin(adapter_analysis), "$analysis"
    )

    indicator_differences = []
    for timeframe in REQUIRED_TIMEFRAMES:
        adapter_frame = engine.calculate_indicators(
            normalize_ohlcv(snapshot["timeframes"][timeframe]).copy()
        )
        direct_frame = direct_frames[timeframe]
        if list(direct_frame.columns) != list(adapter_frame.columns):
            indicator_differences.append({
                "timeframe": timeframe,
                "reason": "COLUMN_MISMATCH",
                "direct_columns": list(direct_frame.columns),
                "adapter_columns": list(adapter_frame.columns),
            })
            continue
        for column in INDICATOR_COLUMNS:
            if column not in direct_frame.columns:
                continue
            try:
                np.testing.assert_allclose(
                    direct_frame[column].to_numpy(dtype=float),
                    adapter_frame[column].to_numpy(dtype=float),
                    rtol=FLOAT_RTOL, atol=FLOAT_ATOL, equal_nan=True,
                )
            except AssertionError as exc:
                indicator_differences.append({
                    "timeframe": timeframe,
                    "column": column,
                    "reason": "INDICATOR_ARRAY_MISMATCH",
                    "details": str(exc).splitlines()[:8],
                })

    candle_counts = {tf: len(snapshot["timeframes"][tf])
                     for tf in REQUIRED_TIMEFRAMES}
    status = "PASS" if not differences and not indicator_differences else "FAIL"
    report = {
        "status": status,
        "checked_at_utc": datetime.now(timezone.utc).isoformat(),
        "symbol": snapshot["symbol"],
        "venue": snapshot["venue"],
        "market_type": snapshot["market_type"],
        "data_source": snapshot["source"],
        "fetch_count": len(REQUIRED_TIMEFRAMES),
        "single_snapshot_reused": True,
        "shared_request_end_timestamp": snapshot_end_timestamp,
        "candle_counts": candle_counts,
        "comparison": {
            "analysis_field_differences": differences,
            "indicator_array_differences": indicator_differences,
            "float_rtol": FLOAT_RTOL,
            "float_atol": FLOAT_ATOL,
        },
        "direct_summary": {
            "market_decision": direct["market_decision"],
            "route_decision": direct["route_decision"],
            "final_route": direct["final_route"],
        },
        "adapter_summary": {
            "market_decision": adapted["market_decision"],
            "route_decision": adapted["route_decision"],
            "final_route": adapted["final_route"],
        },
        "execution_enabled": False,
        "position_sizing_performed": False,
        "git_ref": os.getenv("GITHUB_REF", "local"),
        "git_sha": os.getenv("GITHUB_SHA", "unknown"),
        "engine_sha256": _sha256("btc_analyzer.py"),
        "adapter_sha256": _sha256("v4_multi_symbol_adapter.py"),
    }

    # Persist the exact source data so this run can be reproduced later.
    snapshot_payload = {
        "captured_at_utc": report["checked_at_utc"],
        "symbol": snapshot["symbol"],
        "venue": snapshot["venue"],
        "market_type": snapshot["market_type"],
        "source": snapshot["source"],
        "candle_counts": candle_counts,
        "timeframes": snapshot["timeframes"],
    }
    Path(snapshot_path).write_text(
        json.dumps(snapshot_payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    Path(report_path).write_text(
        json.dumps(report, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
    print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--symbol", default="BTC_IRT")
    parser.add_argument("--limit", type=int, default=500)
    parser.add_argument("--report", default="bitpin_parity_report.json")
    parser.add_argument("--snapshot", default="bitpin_candle_snapshot.json")
    args = parser.parse_args()
    report = run_parity(args.symbol, args.limit, args.report, args.snapshot)
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
