import copy
import unittest

from scripts.six_check_review import evaluate, markdown


class Six(unittest.TestCase):
    def setUp(self):
        meta=dict(model="v",estimate_vintage="2026-12-29T05:55:00+08:00",asof_price_date="2026-12-28")
        self.report=dict(meta,lean_screen_audit=[])
        self.full=dict(meta,all_model_rows=[],policy=dict(Aplus_price_upside_pct=30),
                       price_freshness=dict(equity_source_may_be_stale=False))
        self.review=dict(strategy_review_status="AWAITING_FIRST_PROSPECTIVE_OUTCOME",
                         research_only=dict(status="RESEARCH_ONLY",candidates=[]),source_errors=[])
        for i in range(6):
            key=dict(code=str(1000+i),market="TWSE")
            self.review["research_only"]["candidates"].append(key)
            self.report["lean_screen_audit"].append(dict(key,lean_exclusions=[],adv20_ntd=12000000,
                lean_facts=dict(net_income_ttm_k=10,ocf_ttm_k=8,ocf_to_net_income=.8,
                                reference_close=100,adv20_ntd=12000000)))
            self.full["all_model_rows"].append(dict(key,rankable=True,reference_close=100,
                price_date=meta["asof_price_date"],base=dict(target_price=130),scenario_upside_pct=30,
                recommendation_blocked=False,certification=dict(gates_passed=[
                    "original_eight_quarter_statements","auditor_scope","nonoperating_components",
                    "fully_diluted_shares","cash_and_working_capital","tradability"])))
        self.r=self.full["all_model_rows"][0]
        self.a=self.report["lean_screen_audit"][0]

    def run_review(self):
        return evaluate(self.report,self.full,self.review)

    def test_five_only_no_global_wait_or_automatic_certification(self):
        before=copy.deepcopy(self.full)
        data=self.run_review()
        self.assertEqual(data["candidates"],[str(1000+i) for i in range(5)])
        self.assertEqual(data["checks"]["PASS"],30)
        self.assertEqual(data["ready_for_formal_review"],[])
        self.assertEqual(data["deferred"],1)
        self.assertNotIn("1005",markdown(data))
        self.assertEqual(before,self.full)
        self.review["strategy_review_status"]="BOTH_DIAGNOSTIC_HURDLES_MET_MANUAL_REVIEW_ONLY"
        data=self.run_review()
        self.assertEqual(data["ready_for_formal_review"],data["candidates"])
        self.assertEqual(data["formal_Aplus_created"],0)

    def test_turnover_does_not_prove_exit(self):
        self.r["certification"]={}
        x=self.run_review()["rows"][0]
        self.assertEqual(x["passed"],2)
        self.assertEqual(x["volume_check"],"PASS")
        self.assertEqual(x["checks"]["流動性"],"PENDING")
        self.assertFalse(x["candidate"])
        self.assertIn("1000",self.run_review()["initial_screen_codes"])
        self.a["lean_facts"]["adv20_ntd"]=self.a["adv20_ntd"]=11999999
        self.assertNotIn("1000",self.run_review()["initial_screen_codes"])

    def test_severe_risk_veto(self):
        self.r["insider_sell_overlay"]=dict(tier="HIGH_REVIEW")
        self.assertNotIn("1000",self.run_review()["candidates"])
        self.assertNotIn("1000",self.run_review()["initial_screen_codes"])
        self.r["insider_sell_overlay"]={}
        self.r["recommendation_blocked"]=True
        self.assertNotIn("1000",self.run_review()["candidates"])

    def test_missing_negative_and_mismatched(self):
        self.a["lean_facts"].update(ocf_ttm_k=-1,ocf_to_net_income=-.1)
        self.assertEqual(self.run_review()["rows"][0]["checks"]["現金流"],"FAIL")
        self.a["lean_facts"].update(net_income_ttm_k=0)
        self.r["base"]["target_price"]=110
        self.r["certification"]["gates_failed"]=["nonoperating_components"]
        checks=self.run_review()["rows"][0]["checks"]
        self.assertEqual(checks["現金流"],"PENDING")
        self.assertEqual(checks["估值價差"],"PENDING")
        self.assertEqual(checks["獲利品質"],"FAIL")

    def test_do_not_mix_snapshots_or_duplicate_codes(self):
        self.report["lean_screen_audit"].append(self.a)
        self.assertFalse(self.run_review()["rows"])
        self.report["lean_screen_audit"].pop()
        self.full["price_freshness"]["equity_source_may_be_stale"]=True
        self.assertFalse(self.run_review()["rows"])
        self.full["price_freshness"]["equity_source_may_be_stale"]=False
        self.full["estimate_vintage"]="stale"
        self.assertFalse(self.run_review()["rows"])
