import unittest

import pandas as pd

from v4_historical_validation import (
    HistoricalDataError,
    align_closed_history,
    closed_candles_as_of,
    decision_times,
    next_base_candle,
)


def frame(step, count=8, start=0):
    return pd.DataFrame([
        {
            "timestamp": start + i * step,
            "open": 100 + i,
            "high": 102 + i,
            "low": 99 + i,
            "close": 101 + i,
            "volume": 10,
        }
        for i in range(count)
    ])


class HistoricalTimeAlignmentTests(unittest.TestCase):
    def test_open_timestamp_candle_is_not_used_before_close(self):
        candles = frame(300)
        selected = closed_candles_as_of(candles, "5m", 300)
        self.assertEqual(selected["timestamp"].tolist(), [0])
        self.assertNotIn(300, selected["timestamp"].tolist())

    def test_candle_becomes_available_exactly_at_close_time(self):
        candles = frame(300)
        selected = closed_candles_as_of(candles, "5m", 600)
        self.assertEqual(selected["timestamp"].tolist(), [0, 300])

    def test_higher_timeframes_use_last_fully_closed_bar(self):
        frames = {
            "5m": frame(300, 12),
            "15m": frame(900, 8),
            "1h": frame(3600, 8),
        }
        aligned = align_closed_history(frames, 3600)
        self.assertEqual(int(aligned["5m"].iloc[-1]["timestamp"]), 3300)
        self.assertEqual(int(aligned["15m"].iloc[-1]["timestamp"]), 2700)
        self.assertEqual(int(aligned["1h"].iloc[-1]["timestamp"]), 0)

    def test_decision_time_is_base_candle_close_not_open(self):
        self.assertEqual(decision_times(frame(300, 3)), [300, 600, 900])

    def test_execution_uses_next_candle_open(self):
        candles = frame(300, 4)
        nxt = next_base_candle(candles, 600)
        self.assertEqual(nxt["timestamp"], 600)
        self.assertEqual(nxt["open"], 102)

    def test_rejects_unknown_timestamp_convention(self):
        with self.assertRaises(HistoricalDataError):
            closed_candles_as_of(frame(300), "5m", 300, timestamp_kind="guess")

    def test_close_timestamp_mode_does_not_subtract_interval(self):
        selected = closed_candles_as_of(
            frame(300), "5m", 300, timestamp_kind="close"
        )
        self.assertEqual(selected["timestamp"].tolist(), [0, 300])


if __name__ == "__main__":
    unittest.main(verbosity=2)
