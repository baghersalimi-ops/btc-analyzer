import unittest
import tempfile
import csv
from pathlib import Path
from v4_execution_cost_diagnostic import evaluate, write_csv

class ExecutionCostDiagnosticTests(unittest.TestCase):
    def setUp(self):
        self.row = {"planned_entry":"100","planned_stop":"99","planned_tp1":"101"}

    def test_one_r_breakout_loses_gross_1r_after_positive_slippage(self):
        zero = evaluate(self.row, 100, 0, 0)
        five = evaluate(self.row, 100, 5, 0)
        self.assertAlmostEqual(zero["gross_fill_rr_tp1"], 1.0)
        self.assertLess(five["gross_fill_rr_tp1"], 1.0)

    def test_fees_reduce_net_reward_risk_ratio(self):
        no_fee = evaluate(self.row, 100, 0, 0)
        with_fee = evaluate(self.row, 100, 0, 10)
        self.assertLess(with_fee["net_cost_adjusted_rr_tp1"], no_fee["net_cost_adjusted_rr_tp1"])

    def test_csv_writer_accepts_optional_fields_on_later_rows(self):
        rows = [
            {"route": "BREAKOUT", "scenario_entry_fill": 100.0},
            {"route": "RETEST", "scenario_entry_fill": 101.0, "matches_recorded_5bps_fill": True},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "diagnostic.csv"
            write_csv(path, rows)
            with path.open(newline="", encoding="utf-8") as f:
                saved = list(csv.DictReader(f))
        self.assertEqual(len(saved), 2)
        self.assertEqual(saved[0]["matches_recorded_5bps_fill"], "")
        self.assertEqual(saved[1]["matches_recorded_5bps_fill"], "True")

    def test_net_target_is_above_gross_target(self):
        m = evaluate(self.row, 100, 5, 10)
        self.assertGreater(m["required_tp1_price_for_net_1r"], 101.5)

if __name__ == "__main__":
    unittest.main()
