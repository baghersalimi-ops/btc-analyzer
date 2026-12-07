"""Synthetic route-level parity matrix for the V3.14 core and V4 adapter.

These deterministic tests exercise all three actionable long routes plus WAIT.
They intentionally bypass market-data/indicator generation and isolate the
route orchestration contract. No network, credentials, sizing, or orders.
"""
from __future__ import annotations

import copy
import unittest

import pandas as pd

import btc_analyzer as core
from v4_multi_symbol_adapter import analyze_symbol_candles, REQUIRED_TIMEFRAMES


def timeframe_result():
    return {
        "price": 100.0,
        "trend": "BULLISH",
        "long_score": 8,
        "short_score": 1,
        "breakout": "NO BREAKOUT",
        "false_breakout": "NO ACTIVE BREAKOUT",
        "retest_momentum": "MOMENTUM FLAT",
        "retest": "NO RECENT BREAKOUT",
        "retest_resistance": 99.0,
        "retest_distance": 1.0,
        "breakout_strength": 0,
        "breakout_distance": 0.0,
        "breakout_volume_ratio": 1.0,
        "rsi": 60.0,
        "macd": 2.0,
        "macd_signal": 1.0,
        "atr": 2.0,
        "ema20": 99.0,
        "ema50": 98.0,
        "ema200": 95.0,
        "support": 97.0,
        "resistance": 110.0,
        "next_resistance": 120.0,
        "distance_support": 3.0,
        "distance_resistance": 10.0,
        "price_action": "NO BREAK",
        "pullback": "NO PULLBACK",
        "entry_quality": "GOOD",
        "long_sl": 96.0,
        "long_tp1": 110.0,
        "long_tp2": 120.0,
        "smart_tp1": 110.0,
        "smart_tp2": 120.0,
        "smart_tp1_source": "ATR",
        "smart_tp2_source": "ATR",
        "long_rr_tp1": 2.5,
        "long_rr_tp2": 5.0,
        "short_sl": 104.0,
        "short_tp1": 90.0,
        "short_tp2": 80.0,
        "next_tp1_status": "CLEAR",
        "smart_tp_mode": "PRE-BREAKOUT",
    }


def scenario_results(name):
    results = {tf: timeframe_result() for tf in REQUIRED_TIMEFRAMES}
    if name == "BREAKOUT":
        results["5m"].update({
            "breakout": "VALID BREAKOUT",
            "retest": "NO RECENT BREAKOUT",
            "retest_momentum": "MOMENTUM FLAT",
        })
    elif name == "RETEST":
        results["5m"].update({
            "breakout": "NO BREAKOUT",
            "retest": "RETEST CONFIRMED",
            "retest_momentum": "MOMENTUM CONFIRMED",
            "retest_resistance": 99.0,
        })
    elif name == "PULLBACK":
        results["15m"].update({
            "pullback": "POSSIBLE BULLISH PULLBACK",
        })
        results["5m"].update({
            "breakout": "NO BREAKOUT",
            "retest": "NO RECENT BREAKOUT",
            "retest_momentum": "MOMENTUM FLAT",
            "price": 100.0,
            "ema20": 99.0,
            "rsi": 60.0,
            "macd": 2.0,
            "macd_signal": 1.0,
            "support": 97.0,
            "resistance": 110.0,
            "next_resistance": 120.0,
            "next_tp1_status": "CLEAR",
            "entry_quality": "GOOD",
        })
    elif name == "WAIT":
        results["1h"]["trend"] = "BEARISH"
        results["15m"]["trend"] = "BEARISH"
        results["5m"].update({
            "breakout": "NO BREAKOUT",
            "retest": "NO RECENT BREAKOUT",
            "retest_momentum": "MOMENTUM FLAT",
            "entry_quality": "POOR",
        })
    else:
        raise ValueError(name)
    return results


class ScenarioEngine:
    """Small adapter-facing engine: synthetic TF analysis + real V3.14 route rules."""
    TIMEFRAMES = getattr(core, "TIMEFRAMES", {})

    def __init__(self, scenario):
        self.fixture = scenario_results(scenario)

    @staticmethod
    def calculate_indicators(frame):
        return frame

    def analyze_timeframe(self, frame, timeframe):
        return copy.deepcopy(self.fixture[timeframe])

    @staticmethod
    def final_decision(results):
        return {"signal": "WAIT", "reason": "synthetic route test"}

    @staticmethod
    def trade_setup_engine(results):
        return {"plan": "SYNTHETIC", "trigger": "ROUTE PARITY TEST"}

    entry_state_engine = staticmethod(core.entry_state_engine)
    pullback_entry_engine = staticmethod(core.pullback_entry_engine)
    pullback_trade_plan_engine = staticmethod(core.pullback_trade_plan_engine)
    retest_trade_plan_engine = staticmethod(core.retest_trade_plan_engine)
    route_priority_engine = staticmethod(core.route_priority_engine)
    final_route_engine = staticmethod(core.final_route_engine)


def direct_route_pipeline(results):
    entry_state = core.entry_state_engine(results)
    pullback_entry = core.pullback_entry_engine(results)
    retest_plan = core.retest_trade_plan_engine(results)
    pullback_plan = core.pullback_trade_plan_engine(results)
    route_decision = core.route_priority_engine(
        results, entry_state, pullback_entry
    )
    route = route_decision["route"]
    if route == "BREAKOUT" and entry_state.get("state") == "ENTRY READY":
        trade_plan = {
            "state": "ENTRY READY",
            "entry": entry_state.get("entry_price"),
            "stop_loss": entry_state.get("long_sl"),
            "tp1": entry_state.get("long_tp1"),
            "tp2": entry_state.get("long_tp2"),
            "rr_tp1": entry_state.get("long_rr_tp1"),
            "rr_tp2": entry_state.get("long_rr_tp2"),
        }
    elif route == "RETEST" and retest_plan.get("entry") is not None:
        trade_plan = retest_plan
    elif route == "PULLBACK" and pullback_plan.get("entry") is not None:
        trade_plan = pullback_plan
    else:
        trade_plan = None
    final_route = core.final_route_engine(route_decision, trade_plan)
    return {
        "entry_state": entry_state,
        "pullback_entry": pullback_entry,
        "retest_trade_plan": retest_plan,
        "pullback_trade_plan": pullback_plan,
        "route_decision": route_decision,
        "trade_plan": trade_plan,
        "final_route": final_route,
    }


def candle_fixture():
    return [
        [i, 100.0 + i * 0.01, 102.0 + i * 0.01,
         99.0 + i * 0.01, 101.0 + i * 0.01, 10.0]
        for i in range(220)
    ]


class RouteParityMatrixTests(unittest.TestCase):
    CASES = {
        "BREAKOUT": "BREAKOUT",
        "RETEST": "RETEST",
        "PULLBACK": "PULLBACK",
        "WAIT": "WAIT",
    }

    def run_case(self, scenario):
        proxy = ScenarioEngine(scenario)
        data = {tf: candle_fixture() for tf in REQUIRED_TIMEFRAMES}
        adapter = analyze_symbol_candles(
            symbol="BTC_IRT",
            venue="BITPIN",
            market_type="SPOT",
            candles_by_timeframe=data,
            engine=proxy,
        )
        direct = direct_route_pipeline(proxy.fixture)
        adapter_route = {key: adapter[key] for key in direct}
        self.assertEqual(direct, adapter_route)
        self.assertFalse(adapter["execution_enabled"])
        self.assertFalse(adapter["position_sizing_performed"])
        return direct

    def test_breakout_route_parity(self):
        result = self.run_case("BREAKOUT")
        self.assertEqual(result["route_decision"]["route"], "BREAKOUT")
        self.assertEqual(result["final_route"]["action"], "ENTRY READY")
        self.assertIsNotNone(result["trade_plan"])

    def test_retest_route_parity(self):
        result = self.run_case("RETEST")
        self.assertEqual(result["route_decision"]["route"], "RETEST")
        self.assertEqual(result["final_route"]["action"], "ENTRY READY")
        self.assertIsNotNone(result["trade_plan"])

    def test_pullback_route_parity(self):
        result = self.run_case("PULLBACK")
        self.assertEqual(result["route_decision"]["route"], "PULLBACK")
        self.assertEqual(result["final_route"]["action"], "ENTRY READY")
        self.assertIsNotNone(result["trade_plan"])

    def test_wait_route_parity(self):
        result = self.run_case("WAIT")
        self.assertEqual(result["route_decision"]["route"], "WAIT")
        self.assertEqual(result["final_route"]["action"], "WAIT")
        self.assertIsNone(result["trade_plan"])

    def test_retest_has_priority_over_breakout_when_both_qualify(self):
        proxy = ScenarioEngine("RETEST")
        proxy.fixture["5m"]["breakout"] = "VALID BREAKOUT"
        entry = core.entry_state_engine(proxy.fixture)
        pullback = core.pullback_entry_engine(proxy.fixture)
        decision = core.route_priority_engine(proxy.fixture, entry, pullback)
        self.assertEqual(decision["route"], "RETEST")
        self.assertTrue(decision["retest_ready"])
        self.assertFalse(decision["breakout_ready"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
