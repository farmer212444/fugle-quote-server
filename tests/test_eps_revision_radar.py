import unittest
from copy import deepcopy
from tw_model_v880.eps_revision_radar import radar


def vintage(day, revenue=100, year=2027):
    bridge = dict(revenue=revenue, gross_margin=.2, operating_expenses=10,
                  nonoperating_net=0, tax_rate=.2, weighted_shares=2,
                  noncontrolling_net_income=0)
    return dict(symbol="TEST", fiscal_year=year,
                issued_at=f"2026-11-{day:02d}T12:00:00+08:00",
                method="independent_operating_bridge",
                sources=[dict(id="synthetic-fixture", available_at="2026-11-01T00:00:00+08:00")],
                scenarios=dict(bear=dict(bridge, gross_margin=.15),
                               base=bridge, bull=dict(bridge, gross_margin=.25)))


class EPSRevisionTests(unittest.TestCase):
    def calc(self, rows):
        return radar(rows, asof="2026-11-20T00:00:00+08:00", symbol="TEST", fiscal_year=2027)

    def test_revision_and_cutoff(self):
        result = self.calc([vintage(10, 120), vintage(2), vintage(25, 200), vintage(15, 200, 2028)])
        self.assertEqual(result["eligible_count"], 2)
        self.assertAlmostEqual(result["base_delta"], 1.6)
        self.assertAlmostEqual(result["base_revision_fraction"], .4)
        self.assertFalse(result["pit_authenticity_verified"])

    def test_one_vintage(self):
        self.assertIsNone(self.calc([vintage(2)])["base_delta"])

    def test_negative_base(self):
        result = self.calc([vintage(2, 20), vintage(10)])
        self.assertIsNone(result["base_revision_fraction"])
        self.assertGreater(result["base_delta"], 0)

    def test_lookahead_source(self):
        bad = vintage(2)
        bad["sources"][0]["available_at"] = "2026-11-03T00:00:00+08:00"
        with self.assertRaisesRegex(ValueError, "LOOKAHEAD_SOURCE"):
            self.calc([bad])

    def test_consensus_rejected(self):
        bad = vintage(2)
        bad["method"] = "consensus"
        with self.assertRaisesRegex(ValueError, "NON_INDEPENDENT_FORECAST"):
            self.calc([bad])

    def test_duplicate_and_unordered(self):
        with self.assertRaisesRegex(ValueError, "DUPLICATE_VINTAGE"):
            self.calc([vintage(2), vintage(2)])
        bad = vintage(2)
        bad["scenarios"]["bear"]["gross_margin"] = .9
        with self.assertRaisesRegex(ValueError, "UNORDERED_SCENARIOS"):
            self.calc([bad])

    def test_invalid_shares_and_missing_sources(self):
        bad = vintage(2)
        bad["scenarios"]["base"]["weighted_shares"] = 0
        with self.assertRaisesRegex(ValueError, "INVALID_BRIDGE"):
            self.calc([bad])
        bad = vintage(2)
        bad["sources"] = []
        with self.assertRaisesRegex(ValueError, "MISSING_SOURCE"):
            self.calc([bad])


if __name__ == "__main__":
    unittest.main()
