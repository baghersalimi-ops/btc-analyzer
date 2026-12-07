import unittest

import pandas as pd

from v4_historical_route_engine import (
    BacktestValidationError,
    CostModel,
    build_report,
    route_statistics,
    simulate_long_trade,
    valid_long_plan,
    generate_route_candidates,
)


PLAN = {"entry": 100.0, "stop_loss": 90.0, "tp1": 110.0, "tp2": 120.0}


def candle(ts, op=100, hi=105, lo=95, cl=100):
    return {"timestamp": ts, "open": op, "high": hi, "low": lo, "close": cl, "volume": 1}


class HistoricalRouteEngineTests(unittest.TestCase):
    def test_valid_plan(self):
        self.assertEqual(valid_long_plan(PLAN), (True, "VALID"))

    def test_rejects_bad_target_order(self):
        self.assertFalse(valid_long_plan({**PLAN, "tp2": 109})[0])

    def test_stop_first_when_stop_and_tp1_same_bar(self):
        robust_plan = {**PLAN, "tp1": 112.0, "tp2": 122.0}
        result = simulate_long_trade(robust_plan, candle(0, hi=113, lo=89), pd.DataFrame())
        self.assertEqual(result["outcome"], "SL")
        self.assertLess(result["realized_r"], -1.0)  # adverse exit slippage + fees

    def test_tp1_then_be_when_be_and_tp2_same_bar(self):
        result = simulate_long_trade(
            PLAN, candle(0, hi=125, lo=99), pd.DataFrame(),
            cost_model=CostModel(0, 0),
        )
        self.assertEqual(result["outcome"], "TP1_THEN_BE")
        self.assertAlmostEqual(result["realized_r"], 0.5)

    def test_tp2_after_tp1(self):
        result = simulate_long_trade(
            PLAN, candle(0, hi=115, lo=101), pd.DataFrame([
                candle(300, op=111, hi=121, lo=105, cl=120)
            ]), cost_model=CostModel(0, 0),
        )
        self.assertEqual(result["outcome"], "TP2_HIT")
        self.assertAlmostEqual(result["realized_r"], 1.5)

    def test_gap_invalid_entry_is_rejected(self):
        result = simulate_long_trade(PLAN, candle(0, op=111), pd.DataFrame())
        self.assertEqual(result["outcome"], "ENTRY_REJECTED_PRICE_OUTSIDE_PLAN")
        self.assertIsNone(result["realized_r"])

    def test_censored_trade_not_counted_as_resolved(self):
        result = simulate_long_trade(
            PLAN, candle(0), pd.DataFrame(), max_holding_bars=3,
            cost_model=CostModel(0, 0),
        )
        self.assertEqual(result["outcome"], "CENSORED")
        self.assertIsNone(result["realized_r"])

    def test_time_exit_after_full_horizon(self):
        bars = pd.DataFrame([candle(300, cl=105), candle(600, cl=106)])
        result = simulate_long_trade(
            PLAN, candle(0), bars, max_holding_bars=3,
            cost_model=CostModel(0, 0),
        )
        self.assertEqual(result["outcome"], "TIME_EXIT")
        self.assertAlmostEqual(result["realized_r"], 0.6)

    def test_fee_and_slippage_reduce_return(self):
        robust_plan = {**PLAN, "tp1": 112.0, "tp2": 122.0}
        zero = simulate_long_trade(
            robust_plan, candle(0, hi=125, lo=95), pd.DataFrame(),
            cost_model=CostModel(0, 0),
        )
        costs = simulate_long_trade(
            robust_plan, candle(0, hi=125, lo=95), pd.DataFrame(),
            cost_model=CostModel(10, 5),
        )
        self.assertLess(costs["realized_r"], zero["realized_r"])


    def test_all_three_routes_are_generated_independently(self):
        class Engine:
            @staticmethod
            def multi_tf_breakout_confirmation(_):
                return {"status": "MULTI-TF BREAKOUT CONFIRMED"}
            @staticmethod
            def retest_trade_plan_engine(_):
                return {"state": "RETEST ENTRY READY", **PLAN}
            @staticmethod
            def pullback_trade_plan_engine(_):
                return {"state": "PULLBACK ENTRY READY", **PLAN}

        results = {
            "5m": {
                "breakout": "VALID BREAKOUT",
                "next_tp1_status": "CLEAR",
                "smart_tp1_source": "CLEAR",
                "rsi": 60,
                "entry_quality": "GOOD",
                "price": 100,
                "long_sl": 90,
                "smart_tp1": 110,
                "smart_tp2": 120,
            },
            "15m": {"trend": "BULLISH"},
            "1h": {"trend": "BULLISH"},
        }
        candidates = generate_route_candidates(results, Engine)
        self.assertEqual(set(candidates), {"BREAKOUT", "RETEST", "PULLBACK"})


    def test_data_gap_leaves_trade_unresolved(self):
        result = simulate_long_trade(
            PLAN, candle(0), pd.DataFrame([candle(600, hi=115, lo=95)]),
            cost_model=CostModel(0, 0),
        )
        self.assertEqual(result["outcome"], "DATA_GAP")
        self.assertIsNone(result["realized_r"])

    def test_actual_next_open_must_preserve_minimum_one_r_to_tp1(self):
        result = simulate_long_trade(
            PLAN, candle(0, op=105), pd.DataFrame(),
            cost_model=CostModel(0, 0),
        )
        self.assertEqual(result["outcome"], "ENTRY_REJECTED_TP1_BELOW_1R")
        self.assertIn("BELOW 1R", result["reason"])
        self.assertAlmostEqual(result["actual_tp1_rr"], 5.0 / 15.0)

    def test_bars_held_counts_until_exit_not_full_horizon(self):
        result = simulate_long_trade(
            PLAN, candle(0, hi=105, lo=89), pd.DataFrame([
                candle(300), candle(600), candle(900)
            ]), max_holding_bars=4, cost_model=CostModel(0, 0),
        )
        self.assertEqual(result["outcome"], "SL")
        self.assertEqual(result["bars_held"], 1)

    def test_statistics(self):
        trades = [
            {"route": "BREAKOUT", "realized_r": 1.0},
            {"route": "BREAKOUT", "realized_r": -0.5},
            {"route": "BREAKOUT", "realized_r": None},
        ]
        stats = route_statistics(trades)
        self.assertEqual(stats["trades_total"], 3)
        self.assertEqual(stats["trades_resolved"], 2)
        self.assertAlmostEqual(stats["net_r"], 0.5)
        self.assertAlmostEqual(stats["win_rate_pct"], 50.0)
        self.assertEqual(stats["sample_size_warning"], "LOW_SAMPLE_LT_30")
        self.assertEqual(len(stats["win_rate_95ci_pct"]), 2)
        report = build_report(trades)
        self.assertEqual(report["routes"]["BREAKOUT"]["trades_total"], 3)
        self.assertEqual(report["routes"]["BREAKOUT"]["entry_filled_count"], 3)
        self.assertEqual(report["routes"]["BREAKOUT"]["trades_rejected"], 0)
        self.assertEqual(report["routes"]["BREAKOUT"]["trades_unresolved"], 1)
        self.assertEqual(report["routes"]["BREAKOUT"]["outcome_counts"], {"UNKNOWN": 3})


if __name__ == "__main__":
    unittest.main(verbosity=2)
