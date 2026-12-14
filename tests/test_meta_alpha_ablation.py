"""Synthetic tests for shadow lineage and paired ablation."""
import unittest
from scripts.meta_alpha_ablation import validate_lineage, drop_factor, paired_ablation

REG = {"base": {"canonical_signal":"upside","group":"value"},
       "stress": {"canonical_signal":"upside","group":"value"},
       "pe": {"canonical_signal":"pe","group":"value"},
       "growth": {"canonical_signal":"growth","group":"growth"}}
CAPS = {"value":.6,"growth":.6}
R = dict(registered_at="2026-01-01T00:00:00+08:00",baseline_id="full",
         challenger_id="drop",holding_sessions=21,cost_policy_sha256="cost",
         benchmark_id="0050",eligibility_policy_sha256="eligibility")
ASOF = "2026-04-01T00:00:00+08:00"


def row():
    b = dict(eligible_universe_sha256="universe",execution_receipt_id="synthetic",
             net_return=.02,stress_net_return=.01,benchmark_net_return=.03,
             max_drawdown=.10)
    c = dict(b,net_return=.05,stress_net_return=.04,max_drawdown=.08)
    return dict(signal_at="2026-02-01T00:00:00+08:00",
                entry_at="2026-02-02T00:00:00+08:00",exit_at="2026-03-02T00:00:00+08:00",
                first_verified_at="2026-03-03T00:00:00+08:00",holding_sessions=21,
                cost_policy_sha256="cost",benchmark_id="0050",
                eligibility_policy_sha256="eligibility",eligible_universe_sha256="universe",
                legs={"full":b,"drop":c})


def run(rows):
    return paired_ablation(registration=R,records=rows,asof=ASOF)


class MetaAlphaTests(unittest.TestCase):
    def test_valid_lineage(self):
        self.assertEqual(validate_lineage({"base":.5,"growth":.5},REG,CAPS)
                         ["group_weights"]["value"],.5)

    def test_duplicate_signal(self):
        with self.assertRaises(ValueError):
            validate_lineage({"base":.2,"stress":.3,"growth":.5},REG,CAPS)

    def test_group_cap(self):
        with self.assertRaises(ValueError):
            validate_lineage({"base":.4,"pe":.4,"growth":.2},REG,CAPS)

    def test_drop(self):
        self.assertAlmostEqual(drop_factor({"a":.3,"b":.3,"c":.4},"c")["a"],.5)

    def test_pair(self):
        a=run([row()])
        self.assertAlmostEqual(a["mean_net_return_delta"],.03)
        self.assertAlmostEqual(a["mean_drawdown_delta"],-.02)
        self.assertFalse(a["factor_removal_approved"])

    def test_missing_leg(self):
        r=row();del r["legs"]["drop"]
        with self.assertRaises(ValueError):run([r])

    def test_universe_mismatch(self):
        r=row();r["legs"]["drop"]["eligible_universe_sha256"]="different"
        with self.assertRaises(ValueError):run([r])

    def test_late_outcome(self):
        r=row();r["first_verified_at"]="2026-05-01T00:00:00+08:00"
        with self.assertRaises(ValueError):run([r])

    def test_overlapping_windows(self):
        with self.assertRaises(ValueError):run([row(),row()])

    def test_empty_is_not_zero(self):
        self.assertIsNone(run([])["mean_net_return_delta"])

    def test_benchmark_mismatch(self):
        r=row();r["legs"]["drop"]["benchmark_net_return"]=.1
        with self.assertRaises(ValueError):run([r])
