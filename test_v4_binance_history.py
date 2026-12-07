import unittest

from v4_binance_history import BinanceHistoryError, fetch_binance_spot_history


def kline(open_ms, close_ms=None, close="100"):
    if close_ms is None:
        close_ms = open_ms + 299999
    return [open_ms, "99", "101", "98", close, "12.5",
            close_ms, "0", 10, "0", "0", "0"]


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload
    def raise_for_status(self):
        return None
    def json(self):
        return self.payload


class FakeSession:
    def __init__(self, payloads):
        self.payloads = list(payloads)
        self.calls = []
    def get(self, url, params, timeout):
        self.calls.append({"url": url, "params": params, "timeout": timeout})
        return FakeResponse(self.payloads.pop(0))


class BinanceHistoryTests(unittest.TestCase):
    def test_paginates_without_inclusive_boundary_duplicates(self):
        session = FakeSession([
            [kline(0), kline(300000)],
            [kline(600000), kline(900000, 1199999)],
        ])
        frame, audit = fetch_binance_spot_history(
            "5m", 0, 1200, max_candles_per_request=2,
            session=session, sleep_seconds=0,
        )
        self.assertEqual(frame.timestamp.tolist(), [0, 300, 600, 900])
        self.assertEqual(audit["request_count"], 2)
        self.assertEqual(audit["raw_duplicate_rows"], 0)
        self.assertEqual(session.calls[1]["params"]["startTime"], 600000)

    def test_counts_raw_duplicates_before_window_filter(self):
        session = FakeSession([[
            kline(0), kline(0), kline(300000),
            kline(600000, 8999999),
        ]])
        frame, audit = fetch_binance_spot_history(
            "5m", 0, 600, max_candles_per_request=10,
            session=session, sleep_seconds=0,
        )
        self.assertEqual(audit["raw_duplicate_rows"], 1)
        self.assertEqual(audit["out_of_window_rows"], 1)
        self.assertEqual(len(frame), 2)

    def test_empty_response_is_recorded_then_fails_closed(self):
        session = FakeSession([[]])
        with self.assertRaises(BinanceHistoryError):
            fetch_binance_spot_history(
                "5m", 0, 600, session=session, sleep_seconds=0,
            )
        self.assertEqual(len(session.calls), 1)

    def test_rejects_malformed_rows_and_bad_resolution(self):
        session = FakeSession([[["bad"]]])
        with self.assertRaises(BinanceHistoryError):
            fetch_binance_spot_history(
                "5m", 0, 600, session=session, sleep_seconds=0,
            )
        with self.assertRaises(BinanceHistoryError):
            fetch_binance_spot_history(
                "2m", 0, 600, session=FakeSession([]), sleep_seconds=0,
            )

    def test_rejects_limit_over_exchange_cap(self):
        with self.assertRaises(BinanceHistoryError):
            fetch_binance_spot_history(
                "5m", 0, 600, max_candles_per_request=1001,
            )


if __name__ == "__main__":
    unittest.main()
