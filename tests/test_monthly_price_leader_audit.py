import unittest
from scripts.monthly_price_leader_audit import compare, freshness

START="2026-10-30"
END="2026-11-30"

def row(code, close, date):
    return dict(market="TWSE",code=code,close=close,date=date)

def sample():
    a=[row("1234",10,START),row("1235",10,START),row("1236",10,START)]
    b=[row("1234",20,END),row("1235",11,END),row("1236",9,END)]
    s=dict(selection_committed_at_utc="2026-10-22T18:07:23+00:00",
           archive_eligible_signal_at="2026-10-22T18:06:50+00:00",
           research_top30=[dict(market="TWSE",code="1234")])
    return a,b,s

class MonthlyPriceLeaderAuditTest(unittest.TestCase):
    def test_actual_hit_and_random_baseline(self):
        a,b,s=sample()
        result=compare(a,b,START,END,s,k=1)
        self.assertEqual(result["observed_hits"],1)
        self.assertEqual(result["precision_pct"],100)
        self.assertAlmostEqual(result["random_expected_hits_comparable"],1/3)
        self.assertEqual(result["hits"][0]["price_change_pct"],100)

    def test_late_selection_rejected(self):
        a,b,s=sample()
        s["selection_committed_at_utc"]="2026-10-30T05:31:00+00:00"
        with self.assertRaisesRegex(ValueError,"SELECTION_AFTER_START_CLOSE"):
            compare(a,b,START,END,s,k=1)

    def test_missing_outcome_not_counted_as_verified_failure(self):
        a,b,s=sample()
        b[0]["close"]=None
        result=compare(a,b,START,END,s,k=1)
        self.assertEqual(result["missing_selection_count"],1)
        self.assertIsNone(result["precision_pct"])
        self.assertIsNone(result["selected"][0]["market_rank"])

    def test_duplicate_and_wrong_date_rejected(self):
        a,b,s=sample()
        with self.assertRaisesRegex(ValueError,"DUPLICATE_OR_WRONG_DATE_PRICE"):
            compare(a+[a[0]],b,START,END,s,k=1)
        b[0]["date"]=START
        with self.assertRaisesRegex(ValueError,"DUPLICATE_OR_WRONG_DATE_PRICE"):
            compare(a,b,START,END,s,k=1)

    def test_stale_report_not_current(self):
        result=freshness(dict(asof_price_date="2026-11-10"),dict(date="2026-12-04"))
        self.assertFalse(result["current_ranking_allowed"])
        self.assertEqual(result["calendar_day_gap"],24)
        self.assertTrue(freshness(dict(asof_price_date=END),dict(date=END))["current_ranking_allowed"])
        with self.assertRaisesRegex(ValueError,"RESEARCH_PRICE_AFTER_MANIFEST"):
            freshness(dict(asof_price_date=END),dict(date=START))

    def test_ties_and_nonstock_code(self):
        a,b,s=sample()
        b[1]["close"]=20
        a.append(row("0050",10,START)); b.append(row("0050",100,END))
        result=compare(a,b,START,END,s,k=1)
        self.assertEqual(result["universe_count"],3)
        self.assertEqual(result["leaders"][0]["code"],"1234")

if __name__=="__main__":
    unittest.main()
