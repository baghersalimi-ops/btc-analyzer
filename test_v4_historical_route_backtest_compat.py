import unittest
from unittest.mock import patch

import pandas as pd

import v4_historical_route_backtest as backtest


class AnalyzeAtCompatibilityTests(unittest.TestCase):
    def test_three_argument_call_builds_and_caches_timestamp_arrays(self):
        intervals = {"5m": 300, "15m": 900, "1h": 3600}
        frames = {
            tf: pd.DataFrame({
                "timestamp": [i * seconds for i in range(250)],
                "open": [100.0] * 250,
                "high": [101.0] * 250,
                "low": [99.0] * 250,
                "close": [100.0] * 250,
                "volume": [1.0] * 250,
            })
            for tf, seconds in intervals.items()
        }
        cache = {
            "15m": {"timestamp": None, "result": None},
            "1h": {"timestamp": None, "result": None},
        }

        with patch.object(backtest.analyzer, "calculate_indicators", side_effect=lambda frame: frame):
            with patch.object(
                backtest.analyzer,
                "analyze_timeframe",
                side_effect=lambda _frame, tf: {"timeframe": tf},
            ):
                first = backtest.analyze_at(250 * 3600, frames, cache)
                cached_arrays = cache["_timestamp_arrays"]
                second = backtest.analyze_at(250 * 3600, frames, cache)

        self.assertEqual(set(first), {"5m", "15m", "1h"})
        self.assertEqual(set(second), {"5m", "15m", "1h"})
        self.assertIs(cache["_timestamp_arrays"], cached_arrays)
        self.assertEqual(set(cached_arrays), {"5m", "15m", "1h"})


if __name__ == "__main__":
    unittest.main(verbosity=2)
