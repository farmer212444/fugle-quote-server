"""Synthetic contracts; no empirical performance claim."""
import unittest

from scripts.alpha_dna import compare_cohorts
from scripts.anti_alpha import assess, METRICS

FORMATION = "2026-07-01T09:00:00+08:00"
END = "2026-08-01T09:00:00+08:00"
EARLY = "2026-01-01T09:00:00+08:00"


def outcome(code, ret):
    return dict(code=code, net_total_return=ret, return_kind="net_total_return",
                formation_at=FORMATION, outcome_end=END, receipt_id="synthetic")


def snap(code, x, available=EARLY, sector="A"):
    return dict(code=code, observed_at=EARLY, available_at=available,
                receipt_id="synthetic", sector=sector, size_bucket="small",
                features={"x": x})


def cohort(**changes):
    args = dict(formation_at=FORMATION, outcome_end=END, top_n=1,
                universe_codes=["L", "M", "W"],
                returns=[outcome("L", -.5), outcome("M", 0), outcome("W", .5)],
                snapshots=[snap("L", 0), snap("M", 1), snap("W", 3)],
                feature_names=["x"])
    args.update(changes)
    return compare_cohorts(**args)


def obs(v, available=EARLY):
    return dict(value=v, observed_at=EARLY, available_at=available,
                receipt_id="synthetic")


def review(**values):
    return assess(asof=FORMATION, industry_scope="nonfinancial_industrial",
                  observations={k: obs(v) for k, v in values.items()})


class AlphaDNATests(unittest.TestCase):
    def test_matched_tails_and_all_windows(self):
        r = cohort()
        self.assertFalse(r["predictive_power_certified"])
        for days in (30, 60, 90, 180):
            w = r["windows"][days]
            self.assertEqual(w["winners"]["features"]["x"]["mean_difference"], 2)
            self.assertEqual(w["losers"]["features"]["x"]["mean_difference"], -1)

    def test_late_revision_cannot_change_earlier_signal(self):
        rows = [snap("L", 0), snap("M", 1), snap("W", 3),
                snap("W", 999, available="2026-06-15T09:00:00+08:00")]
        self.assertEqual(cohort(snapshots=rows)["windows"][30]["winners"]
                         ["features"]["x"]["mean_difference"], 2)

    def test_incomplete_returns_fail_closed(self):
        with self.assertRaises(ValueError):
            cohort(returns=[outcome("L", -.5), outcome("W", .5)])

    def test_unmatched_not_zero(self):
        rows = [snap("L", 0), snap("M", 1), snap("W", 3, sector="B")]
        w = cohort(snapshots=rows)["windows"][30]["winners"]
        self.assertEqual(w["unmatched_count"], 1)
        self.assertIsNone(w["features"]["x"]["mean_difference"])

    def test_duplicate_snapshot_rejected(self):
        rows = [snap("L", 0), snap("M", 1), snap("W", 3), snap("W", 7)]
        with self.assertRaises(ValueError):
            cohort(snapshots=rows)

    def test_bad_return_rejected(self):
        with self.assertRaises(ValueError):
            cohort(returns=[outcome("L", -1.5), outcome("M", 0), outcome("W", .5)])


class AntiAlphaTests(unittest.TestCase):
    def test_missing_is_unknown(self):
        self.assertEqual(review()["tier"], "UNKNOWN")

    def test_cash_and_receivables_risk(self):
        r = review(revenue_yoy=.10, operating_cashflow_yoy=-.30, ar_yoy=.40)
        self.assertEqual(r["tier"], "HIGH_REVIEW")
        self.assertIn("CASHFLOW_DIVERGENCE", r["flags"])
        self.assertFalse(r["formal_veto"])

    def test_future_and_nonfinite_data_rejected(self):
        r = assess(asof=FORMATION, industry_scope="nonfinancial_industrial",
                   observations={"revenue_yoy": obs(.1, END),
                                 "pledged_share_pct": obs(float("nan"))})
        self.assertIn("revenue_yoy", r["missing"])
        self.assertIn("pledged_share_pct", r["missing"])

    def test_complete_no_flag_not_certification(self):
        v = dict.fromkeys(METRICS, 0.)
        v.update(roic=.12, wacc=.08)
        r = review(**v)
        self.assertEqual(r["tier"], "NO_OBSERVED_FLAG")
        self.assertFalse(r["eligible_for_production_veto"])
        self.assertFalse(r["historical_PIT_certified"])

    def test_financial_scope_not_scored(self):
        r = assess(asof=FORMATION, industry_scope="bank", observations={})
        self.assertEqual(r["tier"], "OUT_OF_SCOPE")


if __name__ == "__main__":
    unittest.main()
