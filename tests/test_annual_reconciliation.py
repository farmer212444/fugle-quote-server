import unittest
from unittest.mock import patch
from scripts import annual_reconciliation as a
from scripts import annual_sec_crosscheck as sec
from scripts.annual_source_bridge import warmup

class HistoricalReview(unittest.TestCase):
    def test_dated_history(self):
        dates={f"{y-1}-12":{"days":[f"{y-1}-12-{i:02}" for i in range(1,22)]} for y in a.HISTORY}
        req=list(warmup("TWSE",dates))
        self.assertEqual(len(req),57)
        self.assertEqual(req[0][0],"2023-12-03")
        with self.assertRaises(ValueError):
            a.diagnostic_pool(2024,"TWSE",{},[{}]*19)

    def test_index_is_not_certification(self):
        record=["2330","","","","","IFRSs合併財報","","202303_2330_AI1.pdf","111","112/11/14 17:14:21","無"]
        with patch.object(a,"html_rows",return_value=[record]):
            lookup=lambda: a.filing(b"","2330","2023-Q3","2024-01-01")["status"]
            self.assertEqual(lookup(),"INDEX_ONLY")
            record[-1]=""
            self.assertEqual(lookup(),"CHECK_CORRECTION")
            record[-2]="113/01/02 10:30:00"
            self.assertEqual(lookup(),"LATE_OR_SAME_DAY")
            record[0]="2317"
            self.assertEqual(lookup(),"ABSENT_OR_AMBIGUOUS")

    def test_ambiguous_rights_and_missing_prices(self):
        r={"code":"2330"}
        self.assertEqual(a.endpoint(r,{},{},{"2330":None},{})["status"],"RIGHTS_OR_COMPLEX_EVENT")
        self.assertEqual(a.endpoint(r,{},{},{},{})["status"],"QUOTE_MISSING")

    def test_mismatched_filing_numbers_block_ttm(self):
        rows=[dict(code="2330",market="TWSE",period=p) for p in a.dependencies(2026)*2]
        r=sec.reconcile(2026,rows)
        self.assertEqual(r["matched"],0)
        self.assertIsNone(r["ttm_eps"])
        self.assertFalse(r["tw_revision_history_verified"])
        rows[0]["period"]="2026-Q3"
        with self.assertRaises(ValueError):
            sec.reconcile(2026,rows)
