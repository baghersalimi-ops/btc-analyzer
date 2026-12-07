import unittest

from v4_multi_symbol_adapter import (
    CandleValidationError,
    MIN_CANDLES,
    analyze_symbol_candles,
    normalize_ohlcv,
)


def sample_candles(count=MIN_CANDLES):
    return [
        [i, 100 + i * 0.1, 102 + i * 0.1, 99 + i * 0.1, 101 + i * 0.1, 10]
        for i in range(count)
    ]


class StubEngine:
    TIMEFRAMES = {"1m": {}, "5m": {}, "15m": {}, "1h": {}}

    @staticmethod
    def calculate_indicators(frame):
        return frame

    @staticmethod
    def analyze_timeframe(frame, timeframe):
        return {
            "price": float(frame.iloc[-1]["close"]),
            "trend": "BEARISH",
            "long_score": 1,
            "short_score": 4,
            "breakout": "NO BREAKOUT",
            "retest": "NO RETEST",
            "retest_momentum": "MOMENTUM FLAT",
            "price_action": "NO BREAK",
            "rsi": 40,
            "distance_support": 1.0,
            "distance_resistance": 1.0,
            "entry_quality": "POOR",
            "long_sl": 90,
            "long_tp1": 110,
            "long_tp2": 120,
            "smart_tp1": 110,
            "smart_tp2": 120,
            "smart_tp1_source": "ATR",
            "smart_tp2_source": "ATR",
            "next_tp1_status": "CLEAR",
            "smart_tp_mode": "PRE-BREAKOUT",
            "long_rr_tp1": 1.0,
            "long_rr_tp2": 2.0,
        }

    @staticmethod
    def final_decision(results):
        return {"signal": "WAIT"}

    @staticmethod
    def trade_setup_engine(results):
        return {"plan": "SHORT READY", "trigger": "TEST SHORT"}

    @staticmethod
    def entry_state_engine(results):
        return {
            "state": "WAIT", "entry_price": 100, "long_sl": 90,
            "long_tp1": 110, "long_tp2": 120,
            "long_rr_tp1": 1.0, "long_rr_tp2": 2.0,
        }

    @staticmethod
    def pullback_entry_engine(results):
        return {"status": "NO PULLBACK ENTRY"}

    @staticmethod
    def pullback_trade_plan_engine(results):
        return {"state": "WAIT", "entry": None}

    @staticmethod
    def retest_trade_plan_engine(results):
        return {"state": "WAIT", "entry": None}

    @staticmethod
    def route_priority_engine(results, entry_state, pullback_entry):
        return {"route": "WAIT", "reason": "NO ROUTE"}

    @staticmethod
    def final_route_engine(route_decision, trade_plan):
        return {
            "route": route_decision["route"],
            "action": "WAIT",
            "ready": False,
            "reason": route_decision["reason"],
        }


class AdapterTests(unittest.TestCase):
    def test_normalizes_and_sorts_candles(self):
        rows = sample_candles()
        normalized = normalize_ohlcv([rows[2], rows[0], rows[1], *rows[3:]])
        self.assertEqual(len(normalized), MIN_CANDLES)
        self.assertEqual(normalized["ts"].tolist(), sorted(normalized["ts"].tolist()))

    def test_accepts_dict_candles(self):
        rows = [
            {"timestamp": r[0], "open": r[1], "high": r[2],
             "low": r[3], "close": r[4], "volume": r[5]}
            for r in sample_candles()
        ]
        self.assertEqual(len(normalize_ohlcv(rows)), MIN_CANDLES)

    def test_rejects_insufficient_history(self):
        with self.assertRaises(CandleValidationError):
            normalize_ohlcv(sample_candles(MIN_CANDLES - 1))

    def test_rejects_invalid_ohlc(self):
        rows = sample_candles()
        rows[10][2] = 50
        with self.assertRaises(CandleValidationError):
            normalize_ohlcv(rows)

    def test_requires_all_timeframes(self):
        with self.assertRaises(CandleValidationError):
            analyze_symbol_candles("BTCUSDT", "BINANCE", "SPOT", {}, StubEngine)

    def test_runs_v314_pipeline_without_enabling_execution(self):
        data = {tf: sample_candles() for tf in ("1m", "5m", "15m", "1h")}
        result = analyze_symbol_candles(
            "BTCUSDT", "BINANCE", "SPOT", data, StubEngine
        )
        self.assertEqual(result["symbol"], "BTCUSDT")
        self.assertEqual(result["venue"], "BINANCE")
        self.assertTrue(result["short_research_candidate"])
        self.assertEqual(result["route_decision"]["route"], "WAIT")
        self.assertFalse(result["execution_enabled"])
        self.assertFalse(result["position_sizing_performed"])


if __name__ == "__main__":
    unittest.main()
