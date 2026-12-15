import unittest
from alphamax.annual import annual, ranks
from alphamax.core import ContractError, FEATURES
if __package__:
    from .test_alphamax import sample_rows
else:
    from test_alphamax import sample_rows


class AnnualTests(unittest.TestCase):
    def test_ties(self):
        self.assertEqual(ranks([1, 1, 2, 999]), [-.5, -.5, .25, .75])

    def test_order_and_unseen(self):
        rows = sample_rows()
        day = rows[-1]["signal_date"]
        report = annual(rows, day)
        self.assertEqual(len(report["picks"]), 10)
        self.assertTrue(report["cohorts"])
        for r in rows:
            if r["label_available_at"] >= day:
                r["total_return_12m"] = -1
        self.assertEqual(report["picks"], annual(rows[::-1], day)["picks"])

    def test_maturity(self):
        rows = sample_rows()
        day = rows[-1]["signal_date"]
        rows[0].update(total_return_12m=None, label_available_at=None)
        self.assertEqual(annual(rows, day)["cohorts"][0]["signal_date"], "2021-10-01")
        rows[0]["feature_available_at"][FEATURES[0]] = day
        with self.assertRaises(ContractError):
            annual(rows, day)

    def test_no_overlap(self):
        report = annual(sample_rows(), "2025-01-01")
        self.assertEqual(report["nonoverlap_dates"], ["2021-09-01", "2022-10-01", "2023-11-01"])

    def test_paired(self):
        from alphamax.annual import compare
        rows = sample_rows()
        report = annual(rows, "2025-01-01")
        pairs = compare(rows, report, 10)["paired"]
        self.assertEqual([p["day"] for p in pairs], report["nonoverlap_dates"])

    def test_same_day_not_trained(self):
        rows = sample_rows()
        for row in rows[:12]:
            row["label_available_at"] = "2023-12-01"
        before = annual(rows, "2023-12-01")["picks"]
        for row in rows[:12]:
            row["total_return_12m"] = 100 if row["code"] == "1000" else -1
        self.assertEqual(before, annual(rows, "2023-12-01")["picks"])
