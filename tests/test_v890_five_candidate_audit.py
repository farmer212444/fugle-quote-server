import datetime as dt
import math
import unittest
from unittest.mock import patch
from pathlib import Path

from scripts.v890_five_candidate_audit import (
    FOCUS, scenario_stress, equity_watch, flags_and_next,
    validate_vintage, period_contract, conduct, markdown
)

class FiveCandidateAuditTests(unittest.TestCase):
    def test_explicit_dual_stress_and_CB_reset_is_incremental(self):
        share=dict(base_shares=100,conversion_price_down_10pct_full_conversion_shares=105)
        result=scenario_stress(10,16,100,share,False)
        self.assertAlmostEqual(result["base"]["target_price"],160)
        self.assertAlmostEqual(result["double10"]["target_price"],129.6)
        self.assertAlmostEqual(result["double20"]["target_price"],102.4)
        self.assertAlmostEqual(result["double30"]["target_price"],78.4)
        self.assertAlmostEqual(result["double10_plus_CB_reset_sensitivity"]["target_price"],123.43,places=2)
        self.assertEqual(result["double10_plus_CB_reset_sensitivity"]["additional_shares_over_baseline"],5)
    def test_no_double_count_when_CB_full_dilution_already_in_share_base(self):
        shares=dict(base_shares=140,conversion_price_down_10pct_full_conversion_shares=142)
        out=scenario_stress(8.52,20.45,84.60,shares,False)
        self.assertLess(out["double10_plus_CB_reset_sensitivity"]["target_price"],out["double10"]["target_price"])
        self.assertGreater(out["double10_plus_CB_reset_sensitivity"]["target_price"],out["double20"]["target_price"])
        with self.assertRaisesRegex(ValueError,"LESS_THAN_BASE"):
            scenario_stress(10,15,70,dict(base_shares=100,
                conversion_price_down_10pct_full_conversion_shares=90),False)
    def test_cash_raise_hypothetical_never_promotes_formal(self):
        old=96_116_128
        doc=dict(issuer_reviews=[dict(code="8390",equity_issuance=dict(
            originally_scheduled_effective_date="2026-10-21",
            issuance_completed=False,regulator_effectiveness_confirmed=False,
            capital_master_shares_asof_2026_10_06=old,
            filed_new_shares_from_nominal=8_000_000,
            board_max_new_shares=10_000_000,
            filed_amount_source="https://example.com/filing",
            board_source="https://example.com/board"))])
        r=equity_watch(doc,dict(base_shares=old),13.83,182.88,89.7,dt.date(2026,10,20))
        self.assertEqual(r["status"],"SCENARIO_ONLY_NOT_EFFECTIVE_OR_COMPLETED")
        self.assertLess(r["scenarios"]["filed_8m_unconfirmed"]["proforma_price_fixed_profit"],182.88)
        self.assertFalse(r["formal_certified"])
        future=equity_watch(doc,dict(base_shares=old),13.83,182.88,89.7,dt.date(2026,10,22))
        self.assertEqual(future["status"],"SCHEDULED_EFFECTIVE_DATE_ELAPSED_REFRESH_OFFICIAL_STATUS")
        self.assertNotIn("scenarios",future)
    def test_negative_ocf_is_risk_not_auto_sell(self):
        r=flags_and_next("5388",dict(flags=[]),
          dict(share_bridge=dict(bonds=[dict(code="53887",put_date="20261206",
               maturity="20281206",current_terms_verified=False)])),
          dict(cash=dict(ocf_k=-3461479)),
          dict(growth_decelerated_over_20pp=True))
        self.assertTrue(any(x.startswith("NEGATIVE_OCF_IS_CYCLE") for x in r))
        self.assertIn("CB_PUT_REDEMPTION_WINDOW_WITHIN_2026",r)
        self.assertIn("Q3_REVENUE_YOY_GROWTH_DECELERATED_OVER_20PP",r)
        self.assertIn("GROSS_MARGIN_RECOVERY_CAUSAL_DRIVER_UNVERIFIED",r)
    def test_mixed_research_vintages_rejected(self):
        research=dict(estimate_vintage="2026-10-20T05:40:30+08:00",asof_price_date="2026-10-16",
          financial_last_quarter="2026-Q2",revenue_month="2026-09",formal_Aplus_count=0)
        financial=dict(estimate_vintage="2026-10-19T05:40:30+08:00",asof_price_date="2026-10-16",
          financial_last_quarter="2026-Q2",formal_Aplus_count=0)
        with self.assertRaisesRegex(ValueError,"VINTAGE_MISMATCH"):
            validate_vintage(research,{"cash":financial})
    def test_q3_period_contract_and_mixed_documents(self):
        research=dict(estimate_vintage="2026-12-04T14:30:00+08:00",
            asof_price_date="2026-12-04",financial_last_quarter="2026-Q3",
            revenue_month="2026-10",formal_Aplus_count=0)
        self.assertEqual(period_contract(research),("2026-Q3","2025-Q3","2025-Q4",3))
        validate_vintage(research,{"cash":dict(research)})
        with self.assertRaisesRegex(ValueError,"FINANCIAL_PERIOD_MISMATCH"):
            validate_vintage(research,{"cash":dict(research,financial_last_quarter="2026-Q2")})
        for month in ("2026-08","2027-01","2026-13"):
            with self.assertRaises(ValueError):
                period_contract(dict(research,revenue_month=month))
        with self.assertRaisesRegex(ValueError,"PERIOD_ROLLOVER"):
            period_contract(dict(research,financial_last_quarter="2026-Q4"))

    def test_q3_conduct_uses_q3_mirrors_and_period_labels(self):
        row=dict(code="3305",name="fixture",market="TWSE",formal_Aplus=False,
                 reference_close=100,base=dict(eps=10,pe=15,target_price=150))
        research=dict(model="fixture",estimate_vintage="2026-12-04T14:30:00+08:00",
            asof_price_date="2026-12-04",financial_last_quarter="2026-Q3",
            revenue_month="2026-10",formal_Aplus_count=0,top30_provisional=[row])
        shares=dict(base_shares=100,conversion_price_down_10pct_full_conversion_shares=100,
                    bonds=[],unresolved_terms=[],fully_diluted_shares_certified=False,
                    cb_additional_shares=0)
        audit=dict(research,rows=[dict(code="3305",share_bridge=shares,
                   cash=dict(ocf_k=200000),certification=dict(gates_pending=["PIT"]))])
        def fake_load(path):
            if path.name=="latest_research.json":return research
            if path.name=="top3_20261020.json":return dict(review_date="2026-10-20")
            return audit
        calls=[]
        def fake_source(root,period,market,kind):
            calls.append((period,market,kind))
            return {"3305":dict(code="3305",revenue_ytd_k=1000000,
                gross_profit_ytd_k=300000,operating_profit_ytd_k=200000,
                net_income_ytd_k=150000,basic_eps_ytd=6,
                operating_cashflow_ytd_k=200000)},dict(captured_at_utc="2026-12-03T00:00:00Z")
        with patch("scripts.v890_five_candidate_audit.load",side_effect=fake_load), patch(
             "scripts.v890_five_candidate_audit.index_source",side_effect=fake_source), patch(
             "scripts.v890_five_candidate_audit.check_post_financial_quarter_revenue",
             return_value=dict(status="NEXT_QUARTER_MONTH_NOT_PUBLISHED",issuer_checks=[])):
            report=conduct(Path("fixture"))
        self.assertEqual(len(calls),8)
        self.assertIn(("2026-Q3","TWSE","cashflow"),calls)
        self.assertIn(("2025-Q3","TPEX","income"),calls)
        self.assertNotIn(("2026-Q2","TWSE","income"),calls)
        record=report["securities"][0]
        self.assertEqual(record["observed_financial_period"],"2026-Q3")
        self.assertEqual(record["observed_ytd_ocf_ntd_100m"],2)
        self.assertNotIn("observed_H1_eps",record)
        self.assertNotIn("q3_revenue_yoy",record)
        self.assertIn("Q4營收年增",markdown(report))
        self.assertTrue(report["no_formal_Aplus_added"])

    def test_no_legacy_focus_matches_is_explicit_pending_without_stale_values(self):
        research=dict(model="fixture",estimate_vintage="2026-12-04T14:30:00+08:00",
            asof_price_date="2026-12-04",financial_last_quarter="2026-Q3",
            revenue_month="2026-10",formal_Aplus_count=0,
            top30_provisional=[dict(code="2330",formal_Aplus=False)])
        with patch("scripts.v890_five_candidate_audit.load",return_value=research), patch(
             "scripts.v890_five_candidate_audit.index_source",
             return_value=({},dict(captured_at_utc="2026-12-03T00:00:00Z"))) as source, patch(
             "scripts.v890_five_candidate_audit.check_post_financial_quarter_revenue") as revenue:
            report=conduct(Path("fixture"))
            self.assertEqual(source.call_count,8)
            revenue.assert_not_called()
            self.assertEqual(report["status"],"V890_NO_CURRENT_FOCUS_MATCHES_NOT_CERTIFIED")
            self.assertEqual(report["securities"],[])
            self.assertEqual(report["issuer_count"],0)
            self.assertEqual(report["legacy_focus_not_in_current_top30"],list(FOCUS))
            self.assertTrue(report["no_formal_Aplus_added"])
            self.assertTrue(report["unchanged_market_ranking"])
            self.assertFalse(report["publication_PIT_documented"])
            self.assertIn("未估值",markdown(report))
            research["top30_provisional"]=[]
            self.assertEqual(conduct(Path("fixture"))["issuer_count"],0)
            research["top30_provisional"]=None
            with self.assertRaisesRegex(ValueError,"MALFORMED_CURRENT_TOP30"):
                conduct(Path("fixture"))
            research["top30_provisional"]=[]
            source.return_value=({},dict(captured_at_utc="2026-12-05T00:00:00Z"))
            with self.assertRaisesRegex(ValueError,"SOURCE_CAPTURE_AFTER_ESTIMATE"):
                conduct(Path("fixture"))

    def test_total_focus_unique(self):
        self.assertEqual(len(FOCUS),5)
        self.assertEqual(len(set(FOCUS)),5)
if __name__=="__main__":unittest.main()
