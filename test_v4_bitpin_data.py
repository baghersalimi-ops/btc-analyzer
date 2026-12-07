import unittest
from unittest.mock import Mock

from v4_bitpin_data import (
    BitpinDataError,
    fetch_bitpin_candles,
    fetch_bitpin_symbol,
)


def rows(count=225):
    return [
        [i, 100 + i, 103 + i, 99 + i, 102 + i, 12]
        for i in range(count)
    ]


class BitpinClientTests(unittest.TestCase):
    def make_session(self, payload):
        session = Mock()
        response = Mock()
        response.json.return_value = payload
        response.raise_for_status.return_value = None
        session.get.return_value = response
        return session

    def test_requests_correct_symbol_timeframe_and_window(self):
        session = self.make_session({"results": rows()})
        result = fetch_bitpin_candles(
            "BTC_IRT", "15m", 225, session=session, now=1_000_000
        )
        args, kwargs = session.get.call_args
        self.assertTrue(args[0].endswith("/api/v1/mkt/candles/"))
        self.assertEqual(kwargs["params"]["symbol"], "BTC_IRT")
        self.assertEqual(kwargs["params"]["res"], "15m")
        self.assertEqual(kwargs["params"]["from"], 1_000_000 - 225 * 900)
        self.assertEqual(kwargs["params"]["to"], 1_000_000)
        self.assertEqual(len(result), 225)

    def test_accepts_data_envelope_and_array_rows(self):
        session = self.make_session({"data": rows()})
        self.assertEqual(len(fetch_bitpin_candles(
            "BTC_IRT", "1h", session=session, now=2_000_000
        )), 225)

    def test_sorts_and_deduplicates(self):
        raw = rows()
        session = self.make_session({"results": [raw[2], raw[0], raw[1], raw[2], *raw[3:]]})
        result = fetch_bitpin_candles("BTC_IRT", "1m", session=session, now=1_000_000)
        timestamps = [r[0] for r in result]
        self.assertEqual(timestamps, sorted(set(timestamps)))
        self.assertEqual(len(result), 225)

    def test_rejects_unsupported_timeframe_and_limit(self):
        with self.assertRaises(ValueError):
            fetch_bitpin_candles("BTC_IRT", "4h")
        with self.assertRaises(ValueError):
            fetch_bitpin_candles("BTC_IRT", "1m", 1001)

    def test_rejects_unexpected_or_empty_payload(self):
        with self.assertRaises(BitpinDataError):
            fetch_bitpin_candles("BTC_IRT", "1m", session=self.make_session({"error": "bad"}))
        with self.assertRaises(BitpinDataError):
            fetch_bitpin_candles("BTC_IRT", "1m", session=self.make_session({"results": []}))

    def test_fetches_all_four_timeframes_with_source_labels(self):
        session = self.make_session({"results": rows()})
        result = fetch_bitpin_symbol("BTC_IRT", session=session, now=1_000_000)
        self.assertEqual(result["venue"], "BITPIN")
        self.assertEqual(result["market_type"], "SPOT")
        self.assertEqual(result["quote_currency"], "IRT")
        self.assertEqual(set(result["timeframes"]), {"1m", "5m", "15m", "1h"})
        self.assertFalse(result["execution_enabled"])
        self.assertEqual(session.get.call_count, 4)


if __name__ == "__main__":
    unittest.main()
