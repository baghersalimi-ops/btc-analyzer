import unittest

from v4_bitpin_history import BitpinHistoryError, fetch_bitpin_history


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


class BitpinHistoryAuditTests(unittest.TestCase):
    def test_windows_are_non_overlapping_and_empty_windows_are_recorded(self):
        session = FakeSession([
            {"results": [
                [0, 100, 101, 99, 100, 1],
                [300, 100, 101, 99, 100, 1],
            ]},
            {"results": []},
        ])
        frame, audit = fetch_bitpin_history(
            "5m", 0, 600, max_candles_per_request=2,
            sleep_seconds=0, session=session,
        )
        self.assertEqual(len(session.calls), 2)
        self.assertEqual(session.calls[0]["params"]["from"], 0)
        self.assertEqual(session.calls[0]["params"]["to"], 300)
        self.assertEqual(session.calls[1]["params"]["from"], 600)
        self.assertEqual(frame["timestamp"].tolist(), [0, 300])
        self.assertEqual(audit["empty_request_windows"], 1)
        self.assertEqual(audit["request_count"], 2)

    def test_raw_duplicates_invalid_rows_and_out_of_window_rows_are_counted(self):
        session = FakeSession([[
            [0, 100, 101, 99, 100, 1],
            [300, 100, 101, 99, 100, 1],
            [300, 101, 102, 100, 101, 2],
            ["bad-ts", 1, 1, 1, 1, 1],
            [9999, 100, 101, 99, 100, 1],
        ]])
        frame, audit = fetch_bitpin_history(
            "5m", 0, 600, max_candles_per_request=5,
            sleep_seconds=0, session=session,
        )
        self.assertEqual(audit["raw_rows"], 5)
        self.assertEqual(audit["parsed_rows"], 3)
        self.assertEqual(audit["invalid_rows"], 1)
        self.assertEqual(audit["out_of_window_rows"], 1)
        self.assertEqual(audit["raw_duplicate_rows"], 1)
        self.assertEqual(frame["timestamp"].tolist(), [0, 300])
        self.assertEqual(float(frame.iloc[-1]["close"]), 101.0)

    def test_response_over_safety_cap_fails_closed(self):
        session = FakeSession([[
            [0, 100, 101, 99, 100, 1],
            [300, 100, 101, 99, 100, 1],
            [600, 100, 101, 99, 100, 1],
        ]])
        with self.assertRaises(BitpinHistoryError):
            fetch_bitpin_history(
                "5m", 0, 600, max_candles_per_request=2,
                sleep_seconds=0, session=session,
            )

    def test_invalid_resolution_is_rejected(self):
        with self.assertRaises(BitpinHistoryError):
            fetch_bitpin_history("30m", 0, 600, sleep_seconds=0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
