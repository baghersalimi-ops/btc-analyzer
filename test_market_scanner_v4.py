import unittest
from market_scanner_v4 import canonical_symbol, is_okx_crypto_swap, normalize_record, okx_quote_turnover, rank_records, unwrap_list


class ScannerTests(unittest.TestCase):
    def test_unwrap_common_envelopes(self):
        self.assertEqual(unwrap_list({"results": [{"symbol": "BTC"}]}), [{"symbol": "BTC"}])
        self.assertEqual(unwrap_list({"data": {"list": [{"symbol": "ETH"}]}}), [{"symbol": "ETH"}])
        self.assertEqual(unwrap_list({"BTC_USDT": {"price": "1"}}), [{"price": "1", "symbol": "BTC_USDT"}])

    def test_bitpin_symbol_spellings_match(self):
        self.assertEqual(canonical_symbol("btc/irt"), "BTC_IRT")
        self.assertEqual(canonical_symbol("BTC_IRT"), "BTC_IRT")

    def test_okx_crypto_filter_excludes_tokenized_equities(self):
        self.assertTrue(is_okx_crypto_swap({"instId": "BTC-USDT-SWAP", "state": "live", "instCategory": "1"}))
        self.assertFalse(is_okx_crypto_swap({"instId": "SOXL-USDT-SWAP", "state": "live", "instCategory": "3"}))

    def test_okx_base_volume_to_quote_turnover(self):
        self.assertEqual(okx_quote_turnover("2.5", "40000"), 100000.0)
        self.assertIsNone(okx_quote_turnover(None, "40000"))

    def test_normalize_bybit_fraction_change(self):
        row = normalize_record("BYBIT", "LINEAR_PERPETUAL", "BTCUSDT",
                               "65000", "1000000", "0.025", "Trading", "USDT")
        self.assertEqual(row["last_price"], 65000.0)
        self.assertEqual(row["quote_volume_24h"], 1000000.0)
        self.assertEqual(row["change_24h_pct"], 0.025)

    def test_negative_change_is_preserved(self):
        row = normalize_record("BINANCE", "SPOT", "BTCUSDT", "65000", "1000000", "-2.5", "TRADING", "USDT")
        self.assertEqual(row["change_24h_pct"], -2.5)

    def test_rank_separately_by_venue(self):
        rows = [
            normalize_record("BINANCE", "SPOT", "BTCUSDT", 100, 1000, 1, "TRADING", "USDT"),
            normalize_record("BINANCE", "SPOT", "ETHUSDT", 10, 100, 2, "TRADING", "USDT"),
            normalize_record("BYBIT", "LINEAR_PERPETUAL", "BTCUSDT", 100, 5000, 1, "Trading", "USDT"),
            normalize_record("BINANCE", "USD_M_PERPETUAL", "BTCUSDT", 100, 8000, 1, "TRADING", "USDT"),
            normalize_record("OKX", "USDT_PERPETUAL_SWAP", "BTC-USDT-SWAP", 100, 9000, 1, "live", "USDT"),
        ]
        ranked, unranked = rank_records(rows, limit=10)
        self.assertEqual(len(ranked), 5)
        self.assertEqual(len(unranked), 0)
        self.assertEqual({x["venue"] for x in ranked}, {"BINANCE", "BYBIT", "OKX"})
        self.assertEqual({x["market_type"] for x in ranked if x["venue"] == "BINANCE"}, {"SPOT", "USD_M_PERPETUAL"})
        self.assertEqual(len([x for x in ranked if x["venue"] == "BINANCE"]), 3)
        self.assertEqual([x["rank"] for x in ranked if x["venue"] == "BYBIT"], [1])

    def test_missing_quote_volume_not_fabricated(self):
        row = normalize_record("BITPIN", "SPOT", "BTC_IRT", 1, None, None, "TRADING", "IRT")
        ranked, unranked = rank_records([row])
        self.assertEqual(ranked, [])
        self.assertEqual(len(unranked), 1)


if __name__ == "__main__":
    unittest.main()
