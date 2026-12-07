"""Independent, cost-aware historical evaluation for V3.14 long routes.

This module does not alter btc_analyzer.py and never accesses wallets or places
orders. Signals are generated from closed candles; simulated entries occur at
the next 5m candle open. All three routes are evaluated independently.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict
from typing import Any, Iterable

import math
import pandas as pd


ROUTES = ("BREAKOUT", "RETEST", "PULLBACK")


class BacktestValidationError(ValueError):
    pass


@dataclass(frozen=True)
class CostModel:
    fee_bps_per_side: float = 10.0
    slippage_bps_per_side: float = 5.0

    def validate(self) -> None:
        if self.fee_bps_per_side < 0 or self.slippage_bps_per_side < 0:
            raise BacktestValidationError("Fee and slippage must be non-negative")
        if self.fee_bps_per_side >= 10000 or self.slippage_bps_per_side >= 10000:
            raise BacktestValidationError("Fee/slippage must be below 10000 bps")


def valid_long_plan(plan: dict | None) -> tuple[bool, str]:
    if not isinstance(plan, dict):
        return False, "NO PLAN"
    try:
        entry, stop, tp1, tp2 = (
            float(plan[k]) for k in ("entry", "stop_loss", "tp1", "tp2")
        )
    except (KeyError, TypeError, ValueError):
        return False, "MISSING/INVALID LEVEL"
    if not all(math.isfinite(x) for x in (entry, stop, tp1, tp2)):
        return False, "NON-FINITE LEVEL"
    if not (entry > stop > 0):
        return False, "INVALID ENTRY/STOP"
    if not (tp1 > entry and tp2 > tp1):
        return False, "INVALID TARGET ORDER"
    if (tp1 - entry) / (entry - stop) < 1.0:
        return False, "TP1 BELOW 1R"
    return True, "VALID"


def generate_route_candidates(results: dict, engine: Any) -> dict[str, dict]:
    """Build route plans independently, bypassing route-priority arbitration."""
    tf5, tf15, tf1h = results["5m"], results["15m"], results["1h"]
    candidates: dict[str, dict] = {}

    breakout_mtf = engine.multi_tf_breakout_confirmation(results)
    breakout_tp1_status = (
        tf5["next_tp1_status"]
        if tf5["breakout"] == "VALID BREAKOUT"
        else tf5["smart_tp1_source"]
    )
    breakout_ready = all([
        tf1h["trend"] == "BULLISH",
        tf15["trend"] == "BULLISH",
        tf5["breakout"] == "VALID BREAKOUT",
        breakout_mtf["status"] == "MULTI-TF BREAKOUT CONFIRMED",
        tf5["rsi"] < 75,
        breakout_tp1_status != "BLOCKED",
        tf5["entry_quality"] in ("GOOD", "MEDIUM"),
    ])
    if breakout_ready:
        candidates["BREAKOUT"] = {
            "entry": tf5["price"],
            "stop_loss": tf5["long_sl"],
            "tp1": tf5["smart_tp1"],
            "tp2": tf5["smart_tp2"],
        }

    retest = engine.retest_trade_plan_engine(results)
    if retest.get("state") == "RETEST ENTRY READY":
        candidates["RETEST"] = retest

    pullback = engine.pullback_trade_plan_engine(results)
    if pullback.get("state") == "PULLBACK ENTRY READY":
        candidates["PULLBACK"] = pullback

    return candidates


def _fee_r(entry_fill: float, exit_fills: list[tuple[float, float]],
           fee_rate: float, initial_risk: float) -> float:
    # Each tuple is (exit price, fraction of original position).
    fees = entry_fill * fee_rate
    fees += sum(price * fraction * fee_rate for price, fraction in exit_fills)
    return fees / initial_risk


def simulate_long_trade(
    plan: dict,
    entry_candle: dict,
    future_candles: pd.DataFrame,
    *,
    cost_model: CostModel = CostModel(),
    max_holding_bars: int = 288,
) -> dict:
    """Simulate 50% TP1, then 50% TP2 or breakeven, with conservative ordering."""
    cost_model.validate()
    if max_holding_bars < 1:
        raise BacktestValidationError("max_holding_bars must be >= 1")
    ok, reason = valid_long_plan(plan)
    if not ok:
        raise BacktestValidationError(reason)

    slip = cost_model.slippage_bps_per_side / 10000.0
    fee = cost_model.fee_bps_per_side / 10000.0
    entry_fill = float(entry_candle["open"]) * (1.0 + slip)
    stop, tp1, tp2 = (float(plan[k]) for k in ("stop_loss", "tp1", "tp2"))
    if not (entry_fill > stop and entry_fill < tp1):
        return {
            "outcome": "ENTRY_REJECTED_PRICE_OUTSIDE_PLAN",
            "outcome_timestamp": int(entry_candle["timestamp"]),
            "realized_r": None,
            "entry_fill": entry_fill,
            "reason": "NEXT OPEN IS NOT BETWEEN STOP AND TP1",
        }

    risk = entry_fill - stop
    if (tp1 - entry_fill) / risk < 1.0:
        return {
            "outcome": "ENTRY_REJECTED_TP1_BELOW_1R",
            "outcome_timestamp": int(entry_candle["timestamp"]),
            "realized_r": None,
            "entry_fill": entry_fill,
            "planned_entry": float(plan["entry"]),
            "planned_risk": float(plan["entry"]) - stop,
            "actual_risk": risk,
            "tp1_reward_at_actual_fill": tp1 - entry_fill,
            "actual_tp1_rr": (tp1 - entry_fill) / risk,
            "reason": "ACTUAL FILL REDUCES TP1 BELOW 1R",
        }
    bars = pd.concat(
        [pd.DataFrame([entry_candle]), future_candles], ignore_index=True
    ).drop_duplicates("timestamp", keep="first").sort_values("timestamp")
    bars = bars.head(max_holding_bars)
    if bars.empty:
        raise BacktestValidationError("No entry/future candles supplied")

    tp1_hit = False
    exits: list[tuple[float, float]] = []
    outcome = "CENSORED"
    outcome_ts = None
    pnl = 0.0

    def sell_fill(reference: float) -> float:
        return reference * (1.0 - slip)

    bars_processed = 0
    previous_ts = None
    for _, row in bars.iterrows():
        ts = int(row["timestamp"])
        if previous_ts is not None and ts - previous_ts != 300:
            outcome = "DATA_GAP"
            outcome_ts = None
            break
        previous_ts = ts
        bars_processed += 1
        op, hi, lo, cl = (float(row[k]) for k in ("open", "high", "low", "close"))

        if not tp1_hit:
            # Stop-first on any candle touching both SL and TP1.
            if lo <= stop:
                reference = min(stop, op)  # gap-through stop gets the worse open
                fill = sell_fill(reference)
                exits.append((fill, 1.0))
                pnl = fill - entry_fill
                outcome, outcome_ts = "SL", ts
                break
            if hi >= tp1:
                tp1_hit = True
                first_fill = sell_fill(max(tp1, op))
                exits.append((first_fill, 0.5))
                pnl += 0.5 * (first_fill - entry_fill)
                # If TP2 and breakeven are both touched in this same candle,
                # choose breakeven first for the remaining half.
                if lo <= entry_fill:
                    be_fill = sell_fill(min(entry_fill, op))
                    exits.append((be_fill, 0.5))
                    pnl += 0.5 * (be_fill - entry_fill)
                    outcome, outcome_ts = "TP1_THEN_BE", ts
                    break
                if hi >= tp2:
                    second_fill = sell_fill(max(tp2, op))
                    exits.append((second_fill, 0.5))
                    pnl += 0.5 * (second_fill - entry_fill)
                    outcome, outcome_ts = "TP2_HIT", ts
                    break
                continue
        else:
            # After TP1, breakeven is checked before TP2 if both occur in one bar.
            if lo <= entry_fill:
                be_fill = sell_fill(min(entry_fill, op))
                exits.append((be_fill, 0.5))
                pnl += 0.5 * (be_fill - entry_fill)
                outcome, outcome_ts = "TP1_THEN_BE", ts
                break
            if hi >= tp2:
                second_fill = sell_fill(max(tp2, op))
                exits.append((second_fill, 0.5))
                pnl += 0.5 * (second_fill - entry_fill)
                outcome, outcome_ts = "TP2_HIT", ts
                break

    if outcome == "DATA_GAP":
        return {
            "outcome": "DATA_GAP",
            "outcome_timestamp": None,
            "realized_r": None,
            "entry_fill": entry_fill,
            "partial_realized_gross_r": pnl / risk,
            "bars_held": bars_processed,
            "reason": "MISSING 5M CANDLE BEFORE TRADE RESOLUTION",
        }

    if outcome == "CENSORED":
        # If full horizon exists, mark the residual position at the last close.
        if len(bars) >= max_holding_bars:
            last = bars.iloc[-1]
            close_fill = sell_fill(float(last["close"]))
            if tp1_hit:
                exits.append((close_fill, 0.5))
                pnl += 0.5 * (close_fill - entry_fill)
            else:
                exits.append((close_fill, 1.0))
                pnl = close_fill - entry_fill
            outcome, outcome_ts = "TIME_EXIT", int(last["timestamp"])
        else:
            return {
                "outcome": "CENSORED",
                "outcome_timestamp": None,
                "realized_r": None,
                "entry_fill": entry_fill,
                "gross_r": None,
                "cost_r": None,
                "bars_held": bars_processed,
            }

    gross_r = pnl / risk
    cost_r = _fee_r(entry_fill, exits, fee, risk)
    return {
        "outcome": outcome,
        "outcome_timestamp": outcome_ts,
        "realized_r": gross_r - cost_r,
        "gross_r": gross_r,
        "cost_r": cost_r,
        "entry_fill": entry_fill,
        "bars_held": bars_processed,
        "management": "50pct_TP1_then_50pct_TP2_or_BE",
    }


def _wilson_interval(wins: int, total: int, z: float = 1.96):
    if total <= 0:
        return None
    p = wins / total
    denom = 1.0 + z * z / total
    center = (p + z * z / (2 * total)) / denom
    margin = z * math.sqrt((p * (1 - p) / total) + (z * z / (4 * total * total))) / denom
    return [max(0.0, center - margin) * 100.0, min(1.0, center + margin) * 100.0]


def route_statistics(trades: Iterable[dict]) -> dict:
    trades = list(trades)
    rows = [x for x in trades if x.get("realized_r") is not None]
    values = [float(x["realized_r"]) for x in rows]
    wins = [x for x in values if x > 0]
    losses = [x for x in values if x < 0]
    equity, peak, max_dd = 0.0, 0.0, 0.0
    for value in values:
        equity += value
        peak = max(peak, equity)
        max_dd = min(max_dd, equity - peak)
    gross_profit = sum(wins)
    gross_loss = abs(sum(losses))
    return {
        "trades_total": len(trades),
        "trades_resolved": len(rows),
        "trades_rejected": sum(str(x.get("outcome", "")).startswith("ENTRY_REJECTED_") for x in trades),
        "trades_entered": sum(not str(x.get("outcome", "")).startswith("ENTRY_REJECTED_") for x in trades),
        "trades_unresolved": sum(
            x.get("realized_r") is None and not str(x.get("outcome", "")).startswith("ENTRY_REJECTED_")
            for x in trades
        ),
        "win_rate_pct": (len(wins) / len(rows) * 100.0) if rows else None,
        "win_rate_95ci_pct": _wilson_interval(len(wins), len(rows)),
        "sample_size_warning": "LOW_SAMPLE_LT_30" if len(rows) < 30 else None,
        "expectancy_r": (sum(values) / len(values)) if values else None,
        "net_r": sum(values) if values else None,
        "profit_factor": (gross_profit / gross_loss) if gross_loss > 0 else (math.inf if gross_profit > 0 else None),
        "max_drawdown_r": max_dd if rows else None,
    }


def build_report(trades: list[dict], *, metadata: dict | None = None) -> dict:
    by_route = {}
    for route in ROUTES:
        route_trades = [x for x in trades if x.get("route") == route]
        stats = route_statistics(route_trades)
        outcomes = {}
        for trade in route_trades:
            outcome = trade.get("outcome", "UNKNOWN")
            outcomes[outcome] = outcomes.get(outcome, 0) + 1
        stats["entry_filled_count"] = stats["trades_entered"]
        stats["outcome_counts"] = outcomes
        # Keep JSON standards-compliant.
        if stats["profit_factor"] is not None and not math.isfinite(stats["profit_factor"]):
            stats["profit_factor"] = "Infinity"
        by_route[route] = stats
    return {
        "schema_version": "v4.historical-route-report.1",
        "execution_enabled": False,
        "position_sizing_performed": False,
        "metadata": metadata or {},
        "routes": by_route,
        "trades": trades,
    }
