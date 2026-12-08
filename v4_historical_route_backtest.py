#!/usr/bin/env python3
"""Read-only multi-source historical evaluation of V3.14 long routes."""
from __future__ import annotations

import argparse
import json
import hashlib
from pathlib import Path
from datetime import datetime, timedelta, timezone

import pandas as pd

import btc_analyzer as analyzer
from backtest_v314 import TIMEFRAMES
from v4_bitpin_history import fetch_bitpin_history
from v4_binance_history import fetch_binance_spot_history
from v4_historical_validation import normalize_history
from v4_historical_route_engine import (
    CostModel, build_report, generate_route_candidates,
    simulate_long_trade, valid_long_plan,
)


def analyze_at(decision_ts, frames, cache, timestamp_arrays=None):
    # Backward compatibility for the independent execution-hypothesis runner,
    # which calls this helper with the original three-argument signature.
    # Cache the arrays once so the compatibility path does not rebuild them
    # for every 5m decision candle.
    if timestamp_arrays is None:
        timestamp_arrays = cache.get("_timestamp_arrays")
        if timestamp_arrays is None:
            timestamp_arrays = {
                tf: frame["timestamp"].to_numpy(dtype="int64", copy=False)
                for tf, frame in frames.items()
            }
            cache["_timestamp_arrays"] = timestamp_arrays

    results = {}
    for tf in ("5m", "15m", "1h"):
        frame = frames[tf]
        duration = TIMEFRAMES[tf]
        cutoff = decision_ts - duration
        end = timestamp_arrays[tf].searchsorted(cutoff, side="right")
        sample = frame.iloc[max(0, end - 500):end].copy()
        if len(sample) < 220:
            return None
        latest_ts = int(sample["timestamp"].iloc[-1])
        if tf == "5m" or cache[tf]["timestamp"] != latest_ts:
            sample["datetime"] = pd.to_datetime(sample["timestamp"], unit="s", utc=True)
            enriched = analyzer.calculate_indicators(sample)
            result = analyzer.analyze_timeframe(enriched, tf)
            if tf != "5m":
                cache[tf] = {"timestamp": latest_ts, "result": result}
        else:
            result = cache[tf]["result"]
        results[tf] = result
    return results


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=60)
    parser.add_argument("--venue", choices=("BINANCE_SPOT", "BITPIN"), default="BINANCE_SPOT",
                        help="Market-data venue; default Binance Spot")
    parser.add_argument("--symbol", default=None,
                        help="Market symbol; defaults to BTCUSDT for Binance or BTC_IRT for Bitpin")
    parser.add_argument("--fee-bps", type=float, default=10.0,
                        help="Fee per side in basis points; default 10 bps")
    parser.add_argument("--slippage-bps", type=float, default=5.0,
                        help="Adverse slippage per side in basis points; default 5 bps")
    parser.add_argument("--max-holding-bars", type=int, default=288,
                        help="Maximum 5m bars per trade; default 288 (24 hours)")
    parser.add_argument("--output", default="v4_historical_trades.csv")
    parser.add_argument("--report", default="v4_historical_report.json")
    parser.add_argument("--snapshot-dir", default="v4_historical_snapshot")
    args = parser.parse_args()
    if args.days < 1:
        raise SystemExit("--days must be >= 1")
    costs = CostModel(args.fee_bps, args.slippage_bps)
    costs.validate()

    end_dt = datetime.now(timezone.utc)
    start_dt = end_dt - timedelta(days=args.days)
    start_ts, end_ts = int(start_dt.timestamp()), int(end_dt.timestamp())
    venue = args.venue.upper()
    symbol = args.symbol or ("BTCUSDT" if venue == "BINANCE_SPOT" else "BTC_IRT")
    analyzer.SYMBOL = symbol
    frames = {}
    fetch_audit = {}
    for tf, seconds in TIMEFRAMES.items():
        print(f"FETCH {venue} {symbol} {tf}", flush=True)
        history_start_ts = start_ts - 500 * seconds
        if venue == "BINANCE_SPOT":
            raw, fetch_audit[tf] = fetch_binance_spot_history(
                tf, history_start_ts, end_ts, symbol=symbol,
            )
        else:
            raw, fetch_audit[tf] = fetch_bitpin_history(
                tf, history_start_ts, end_ts, symbol=symbol,
            )
        frames[tf] = normalize_history(raw)

    snapshot_dir = Path(args.snapshot_dir)
    snapshot_dir.mkdir(parents=True, exist_ok=True)
    snapshot_files, snapshot_hashes = {}, {}
    for tf, frame in frames.items():
        snapshot_path = snapshot_dir / f"{symbol}_{tf}.csv"
        frame.to_csv(snapshot_path, index=False)
        snapshot_files[tf] = str(snapshot_path)
        snapshot_hashes[tf] = hashlib.sha256(snapshot_path.read_bytes()).hexdigest()

    base = frames["5m"]
    cache = {tf: {"timestamp": None, "result": None} for tf in ("15m", "1h")}
    active_until = {route: None for route in ("BREAKOUT", "RETEST", "PULLBACK")}
    trades, rejected = [], {}
    data_quality = {}
    for tf, frame in frames.items():
        step = TIMEFRAMES[tf]
        diffs = frame["timestamp"].diff().dropna()
        data_quality[tf] = {
            "rows": int(len(frame)),
            "first_timestamp": int(frame["timestamp"].iloc[0]),
            "last_timestamp": int(frame["timestamp"].iloc[-1]),
            "expected_interval_seconds": step,
            "gap_count": int((diffs != step).sum()),
            "missing_candle_estimate": int(sum(max(0, int(delta // step) - 1) for delta in diffs if int(delta) % step == 0)),
            "irregular_interval_count": int((diffs % step != 0).sum()),
            "non_aligned_timestamp_count": int((frame["timestamp"] % step != 0).sum()),
            "duplicate_timestamps_raw": int(fetch_audit[tf]["raw_duplicate_rows"]),
            "duplicate_timestamps_after_normalization": int(frame["timestamp"].duplicated().sum()),
            "raw_rows": int(fetch_audit[tf]["raw_rows"]),
            "invalid_rows": int(fetch_audit[tf]["invalid_rows"]),
            "out_of_window_rows": int(fetch_audit[tf]["out_of_window_rows"]),
            "empty_request_windows": int(fetch_audit[tf]["empty_request_windows"]),
            "request_count": int(fetch_audit[tf]["request_count"]),
        }
    # Reuse contiguous NumPy timestamp arrays in the hot loop. This avoids
    # constructing a pandas Series for every candle and repeated Series
    # searchsorted calls while preserving the exact rolling 500-candle windows.
    timestamp_arrays = {
        tf: frame["timestamp"].to_numpy(dtype="int64", copy=False)
        for tf, frame in frames.items()
    }
    base_timestamps = timestamp_arrays["5m"]
    entry_gap_skips = 0
    for i, row in enumerate(base.itertuples(index=False)):
        decision_ts = int(row.timestamp) + TIMEFRAMES["5m"]
        if decision_ts < start_ts or decision_ts > end_ts:
            continue
        results = analyze_at(decision_ts, frames, cache, timestamp_arrays)
        if results is None:
            continue
        candidates = generate_route_candidates(results, analyzer)
        for route, plan in candidates.items():
            if active_until[route] is not None and decision_ts <= active_until[route]:
                continue
            ok, reason = valid_long_plan(plan)
            if not ok:
                rejected[route + ":" + reason] = rejected.get(route + ":" + reason, 0) + 1
                continue
            next_index = int(base_timestamps.searchsorted(decision_ts, side="left"))
            if next_index >= len(base):
                continue
            if int(base_timestamps[next_index]) != decision_ts:
                entry_gap_skips += 1
                continue
            entry_row = base.iloc[next_index].to_dict()
            future = base.iloc[next_index + 1:next_index + args.max_holding_bars]
            result = simulate_long_trade(
                plan, entry_row, future, cost_model=costs,
                max_holding_bars=args.max_holding_bars,
            )
            trade = {
                "route": route,
                "signal_timestamp": decision_ts,
                "signal_time_utc": datetime.fromtimestamp(decision_ts, timezone.utc).isoformat(),
                "entry_timestamp": int(entry_row["timestamp"]),
                "planned_entry": float(plan["entry"]),
                "planned_stop": float(plan["stop_loss"]),
                "planned_tp1": float(plan["tp1"]),
                "planned_tp2": float(plan["tp2"]),
                **result,
            }
            trades.append(trade)
            active_until[route] = (
                result["outcome_timestamp"]
                if result["outcome_timestamp"] is not None else end_ts
            )
        if i and i % 1000 == 0:
            print(f"PROGRESS {i}/{len(base)} trades={len(trades)}", flush=True)

    eval_base = base.loc[
        (base["timestamp"] >= start_ts) & (base["timestamp"] <= end_ts)
    ].reset_index(drop=True)
    if len(eval_base) >= 2:
        close_curve = eval_base["close"].astype(float)
        normalized = close_curve / float(close_curve.iloc[0])
        drawdown = normalized / normalized.cummax() - 1.0
        buy_hold_benchmark = {
            "method": "first evaluation candle close to last evaluation candle close",
            "start_close": float(close_curve.iloc[0]),
            "end_close": float(close_curve.iloc[-1]),
            "return_pct": float((normalized.iloc[-1] - 1.0) * 100.0),
            "max_drawdown_pct": float(drawdown.min() * 100.0),
            "candles": int(len(eval_base)),
        }
    else:
        buy_hold_benchmark = {"status": "INSUFFICIENT_DATA"}

    report = build_report(trades, metadata={
        "buy_hold_benchmark": buy_hold_benchmark,
        "snapshot_files": snapshot_files,
        "snapshot_sha256": snapshot_hashes,
        "symbol": symbol, "venue": venue,
        "start_utc": start_dt.isoformat(), "end_utc": end_dt.isoformat(),
        "days": args.days, "base_timeframe": "5m",
        "higher_timeframes": ["15m", "1h"],
        "timestamp_kind": "open",
        "entry": "next 5m candle open plus adverse slippage",
        "trade_management": "50% TP1, remaining 50% to TP2 or breakeven",
        "same_bar_policy": "stop-first before TP1; breakeven-first after TP1",
        "fee_bps_per_side": args.fee_bps,
        "slippage_bps_per_side": args.slippage_bps,
        "max_holding_bars": args.max_holding_bars,
        "route_overlap": "independent route cooldowns; routes may overlap each other",
        "short_enabled": False,
        "execution_enabled": False,
        "position_sizing_performed": False,
        "rejected": rejected,
        "data_quality": data_quality,
        "history_fetch_audit": fetch_audit,
        "entry_skipped_due_to_missing_next_5m_candle": entry_gap_skips,
        "data_quality_warning": any(v["gap_count"] > 0 for v in data_quality.values()),
        "market_data_source": "Binance public Spot klines" if venue == "BINANCE_SPOT" else "Bitpin public candles",
    })
    pd.DataFrame(trades).to_csv(args.output, index=False)
    with open(args.report, "w", encoding="utf-8") as handle:
        json.dump(report, handle, ensure_ascii=False, indent=2, allow_nan=False)
    print(json.dumps(report["routes"], ensure_ascii=False, indent=2, allow_nan=False))
    print(f"TRADES_CSV={args.output}")
    print(f"REPORT_JSON={args.report}")


if __name__ == "__main__":
    main()
