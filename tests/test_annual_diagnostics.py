import unittest
from scripts.annual_diagnostics import scenario

class Benchmark(unittest.TestCase):
    def setUp(self):
        self.p=dict(reference_capital_ntd=1e7,max_daily_participation=.05,
                    costs=dict(etf=dict(buy_fee_rate=.001425,sell_fee_rate=.001425,
                    buy_slippage_rate=.001,sell_slippage_rate=.001,half_spread_rate=.0005,
                    sell_tax_rate=.001,minimum_fee_ntd=20)))
        self.b=[dict(date="2025-"+d,open=v,close=v,turnover_ntd=1e10)
                for d,v in zip(("01-02","01-03","01-17","06-18","07-21","12-31"),
                               (300,200,198,50,51,52))]

    def test_split_and_dividends(self):
        for k in self.p["costs"]["etf"]:
            self.p["costs"]["etf"][k]=0
        r=scenario(self.b,self.p,1)
        self.assertAlmostEqual(r["net_return"],(52*4+2.7+4*.36)/200-1)
        self.assertFalse(r["fillability_verified"])

    def test_cost_and_capacity(self):
        self.assertLess(scenario(self.b,self.p,2)["net_return"],scenario(self.b,self.p,1)["net_return"])
        self.b[1]["turnover_ntd"]=100
        with self.assertRaisesRegex(ValueError,"TURNOVER_CAP"):
            scenario(self.b,self.p,1)

    def test_missing_or_reordered(self):
        for b in (self.b[:3]+self.b[4:],self.b[::-1]):
            with self.assertRaisesRegex(ValueError,"ACTION_DATE_OR_ORDER"):
                scenario(b,self.p,1)
