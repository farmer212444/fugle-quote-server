"""No fictitious A+ PASS from 6206 PDF bytes or hypothetical 9802 margins."""
import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.v8108_focus_aplus_repair import (
    build,cost_bridge,full_6206_starter,gm_hurdle,markdown,publish)
from tw_model_v880.evidence import GATES

STAMP="2026-11-10T09:16:28.134918+08:00"
DATE="2026-11-09"

def put(path,obj):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(obj,ensure_ascii=False),encoding="utf-8")

def fixture(root):
    payload=b"%PDF-1.4 pretend test bytes only"
    rel="evidence/v880/originals/6206/presentation.pdf"
    path=root/rel;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(payload)
    doc=dict(issuer="6206",schema="V896_DURABLE_ORIGINAL_PDF_NOT_CERTIFIED",
             documents=[dict(issuer="6206",document_kind="presentation",
                archive_path=rel,document_date="2026-08-12",
                source_url="https://www.flytech.com.tw/presentation.pdf",
                sha256=hashlib.sha256(payload).hexdigest(),captured_at_utc="2026-10-01T00:00:00Z")])
    put(root/"evidence/v880/originals/6206/manifest.json",doc)
    triage=dict(issuer="6206",price_date=DATE,estimate_vintage=STAMP,
                gates=[dict(gate=g,formal_status="PENDING",
                            automatically_certified=False,
                            next_action="需要逐季核對",source_coverage="OBSERVED_PARTIAL")
                       for g in GATES])
    put(root/"rankings/v891_6206_gate_triage.json",triage)
    focus=[]
    for code in ("6206","9802"):
        focus.append(dict(code=code,company_gates_pending=12,
                          company_gates_passed=0,
                          formal_Aplus=False,
                          valuation_period="2026-Q2" if code=="6206" else "2026-Q3",
                          reviewed_period="2026-Q2",
                          strategy_validation_lane="STRATEGY_PIT_OOS_PENDING",
                          price_lane="A_PLUS_PRICE_CANDIDATE_UNVERIFIED" if code=="6206"
                                else "PRICE_HURDLE_NOT_MET",
                          research_upside_pct=53.58 if code=="6206" else -16.37))
    put(root/"rankings/latest_aplus_decision_lanes.json",
        dict(model="V8.10.8",asof_price_date=DATE,estimate_vintage=STAMP,issuers=focus))
    # The core forecast is mathematically internally consistent.
    gross=10000000*0.15
    costs=10000000*0.09
    nonop=0
    pretax=gross-costs+nonop
    net=pretax*.75
    shares=100_000_000
    eps=net*1000/shares
    main=dict(revenue_k=10000000,gross_margin=.15,
              gross_profit_k=gross,opex_ratio=.09,opex_k=costs,
              operating_profit_k=pretax,nonoperating_k=nonop,
              pretax_k=pretax,tax_rate=.25,parent_fraction=1,
              parent_profit_k=net,shares=shares,eps=eps,pe=12,
              target_price=eps*12)
    put(root/"rankings/v886_9802_early_q3.json",
        dict(code="9802",quarter="2026-Q3",
             estimate_vintage=STAMP,
             status="MAIN_RESEARCH_REBASED_ON_ISSUER_SELF_REPORT",
             new=main))
    put(root/"rankings/latest_footwear_review.json",
        dict(estimate_vintage=STAMP,asof_price_date=DATE,
             companies=[dict(code="9802",reference_close=63.0,
                 production_base_eps=eps,production_base_price=eps*12)]))
    cogs=dict(issuer="9802",kind="PUBLISHED_GROUP_COST_OF_SALES_COMPOSITION",
        source=dict(in_repository_original_pdf_archived=False,
            issuer_publication_url="https://example.org/company.pdf"),
        figures={"2025-Q2":dict(revenue_million=5232,gross_profit_million=968,
                    direct_materials_million=2382,direct_labor_million=990,
                    manufacturing_overhead_million=892),
                 "2026-Q2":dict(revenue_million=5258,gross_profit_million=732,
                    direct_materials_million=2515,direct_labor_million=1150,
                    manufacturing_overhead_million=861)})
    put(root/"evidence/v880/factory_ramp/9802_disclosed_cogs.json",cogs)
    return rel,main

class CertificationFocusTests(unittest.TestCase):
    def test_6206_receipts_rehashed_without_signoff(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);rel,main=fixture(root)
            a=build(root)
            starter=a["review_starter"]
            self.assertEqual(starter["originals_sha256_checked"],1)
            self.assertEqual(len(starter["gate_review_starter"]),13)
            self.assertEqual(set(starter["gate_review_starter"]),set(GATES))
            self.assertFalse(starter["review_packs_written"])
            self.assertFalse(starter["formal_Aplus"])
            self.assertTrue(all(g["status"]=="PENDING" and g["reviewer_id"] is None
                                and g["review_completed"] is False
                                for g in starter["gate_review_starter"].values()))
            self.assertEqual(starter["gate_review_starter"]["original_eight_quarter_statements"]["sources"],[])
            self.assertEqual(len(starter["gate_review_starter"]["management_promises"]["sources"]),1)
            pub=publish(root)
            self.assertEqual(pub["formal_pass_added"],0)
            self.assertTrue((root/"rankings/latest_focus_aplus_repair.md").exists())
            self.assertFalse((root/"evidence/v880/review_packs/6206.json").exists())
            self.assertIn("鈺齊-KY",markdown(pub))
            self.assertIn("飛捷",markdown(pub))

    def test_later_real_review_decisions_are_not_blocked_or_reissued(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);fixture(root)
            p=root/"rankings/latest_aplus_decision_lanes.json"
            lanes=json.loads(p.read_text())
            flytech=next(x for x in lanes["issuers"] if x["code"]=="6206")
            flytech["company_gates_pending"]=11
            flytech["company_gates_passed"]=1
            put(p,lanes)
            triage=root/"rankings/v891_6206_gate_triage.json"
            t=json.loads(triage.read_text())
            t["gates"][0]["formal_status"]="NOT_PENDING_IN_MODEL_CHECK_CERTIFICATE"
            put(triage,t)
            result=build(root)
            self.assertEqual(result["first_review_candidate"]["company_gates_passed"],1)
            self.assertEqual(result["first_review_candidate"]["company_gates_pending"],11)
            gate=result["review_starter"]["gate_review_starter"]["original_eight_quarter_statements"]
            self.assertEqual(gate["status"],"MAIN_MODEL_DECISION_EXISTS_NOT_REISSUED")
            self.assertFalse(gate["review_completed"])
            self.assertEqual(result["formal_pass_added"],0)

    def test_genuine_full_quarter_pdf_evidence_feeds_13_gate_starter_not_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            fixture(root)
            financial=dict(period="2026-Q2",sha256="a"*64,
                source_url="https://www.flytech.com.tw/data/investor_season/attached/1234567890123456789.pdf",
                archive_path="evidence/v880/originals/6206/full_statements/2026-Q2/a.pdf",
                captured_at_utc="2026-11-10T02:00:00Z")
            with patch("scripts.v8108_focus_aplus_repair.verify_archive",
                       return_value={"2026-Q2":financial}):
                report=build(root)
            starter=report["review_starter"]
            self.assertEqual(starter["original_eight_quarter_full_pdf_count_verified"],1)
            eight=starter["gate_review_starter"]["original_eight_quarter_statements"]
            self.assertEqual(len(eight["sources"]),1)
            self.assertEqual(eight["sources"][0]["period"],"2026-Q2")
            self.assertEqual(eight["status"],"PENDING")
            self.assertFalse(eight["sources"][0]["origin_authenticated"])
            self.assertFalse(eight["review_completed"])
            self.assertFalse(report["review_pack_not_written"] is False)

    def rollover_fixture(self,root):
        fixture(root)
        put(root/"rankings/v886_9802_early_q3.json",
            dict(status="QUARTER_ALREADY_IN_MAIN_MODEL",code="9802",certified_Aplus=False,
                 estimate_vintage=STAMP,asof_price_date=DATE,financial_last_quarter="2026-Q3"))
        path=root/"rankings/v891_6206_gate_triage.json"
        t=json.loads(path.read_text())
        t.update(status="INDEPENDENT_6206_VALUATION_PENDING",formal_Aplus=False,
                 newly_certified_gates=0,independent_2027_base_price=None,
                 source_valuation_status="6206_EVIDENCE_OR_VINTAGE_PENDING",
                 pending_reason="6206_NOT_IN_EVIDENCE_FOCUS; ValueError:REVENUE_MONTH_NOT_2026_09")
        put(path,t)

    def test_superseded_q3_does_not_reuse_stale_margin_hurdle(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);self.rollover_fixture(root)
            result=publish(root)
            self.assertEqual(result["status"],"PENDING_HISTORICAL_SCENARIO_ROLLOVER")
            self.assertIsNone(result["second_focus"])
            self.assertEqual(result["formal_pass_added"],0)
            self.assertEqual(result["review_starter"]["originals_sha256_checked"],1)
            self.assertIn("待更新",markdown(result))
            p=root/"rankings/latest_aplus_decision_lanes.json"
            d=json.loads(p.read_text());d["issuers"]=[];put(p,d)
            result=publish(root)
            self.assertIsNone(result["review_starter"]["originals_sha256_checked"])
            self.assertIsNone(result["review_starter"]["gate_review_starter"])
            self.assertEqual(result["formal_Aplus_certificates_issued_by_this_report"],0)

    def test_pending_rollover_verifies_expired_pdf_but_does_not_count_it(self):
        from scripts.flytech_full_original_statements import MANIFEST, prior_manifest, quarter_window
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            self.rollover_fixture(root)
            path=root/"rankings/latest_aplus_decision_lanes.json"
            data=json.loads(path.read_text())
            lane=next(x for x in data["issuers"] if x["code"]=="6206")
            lane.update(reviewed_period="2026-Q3",valuation_period="2026-Q3")
            put(path,data)
            archive=prior_manifest(root)
            for period in quarter_window("2026-Q2"):
                raw=period.encode()
                rel="evidence/v880/originals/6206/"+period+".pdf"
                (root/rel).write_bytes(raw)
                archive["documents"].append(dict(period=period,archive_path=rel,
                    source_url="https://www.flytech.com.tw/data/investor_season/attached/1234567890123456789.pdf",
                    sha256=hashlib.sha256(raw).hexdigest(),captured_at_utc=STAMP))
            put(root/MANIFEST,archive)
            with patch("scripts.flytech_full_original_statements.identity",
                       return_value=dict(complete_statements_headings_observed=True)) as verify:
                result=publish(root)
                self.assertEqual(verify.call_count,8)
                starter=result["review_starter"]
                self.assertEqual(starter["historical_quarters_excluded"],["2024-Q3"])
                self.assertEqual(starter["original_quarters_missing"],["2026-Q3"])
                self.assertEqual(starter["original_eight_quarter_full_pdf_count_verified"],7)
                self.assertEqual(result["formal_pass_added"],0)
                self.assertEqual(len(starter["gate_review_starter"]),13)
                for gate in starter["gate_review_starter"].values():
                    self.assertEqual(gate["status"],"PENDING")
                    self.assertNotIn("2024-Q3",[s["period"] for s in gate["sources"]])
                old=archive["documents"][0]
                for change,reason in (({"sha256":"0"*64},"PDF_ARCHIVE_HASH_MISMATCH"),
                                      ({"source_url":"https://invalid.example/report.pdf"},"UNTRUSTED_ARCHIVE_RECORD"),
                                      ({"period":"2024-Q2"},"UNTRUSTED_ARCHIVE_RECORD"),
                                      ({"period":"2026-Q4"},"UNTRUSTED_ARCHIVE_RECORD")):
                    archive["documents"][0]={**old,**change}
                    put(root/MANIFEST,archive)
                    with self.assertRaisesRegex(ValueError,reason):
                        build(root)

    def test_rollover_still_rejects_bad_vintage_and_unknown_pending_reason(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);self.rollover_fixture(root)
            p=root/"rankings/v886_9802_early_q3.json"
            d=json.loads(p.read_text());d["estimate_vintage"]="OLD";put(p,d)
            with self.assertRaisesRegex(ValueError,"INPUT_ESTIMATE_VINTAGE_MISMATCH"):
                build(root)
            self.rollover_fixture(root)
            p=root/"rankings/v891_6206_gate_triage.json"
            d=json.loads(p.read_text());d["pending_reason"]="ValueError:BAD_HASH";put(p,d)
            with self.assertRaisesRegex(ValueError,"INVALID_FLYTECH_ROLLOVER_PENDING"):
                build(root)

    def test_tampering_original_pdf_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);rel,_=fixture(root)
            (root/rel).write_bytes(b"tampered")
            with self.assertRaisesRegex(ValueError,"ORIGINAL_PDF_HASH_MISMATCH"):
                build(root)

    def test_mismatched_vintage_never_combined(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);fixture(root)
            p=root/"rankings/latest_footwear_review.json"
            d=json.loads(p.read_text());d["estimate_vintage"]="2026-11-09T09:00:00+08:00";put(p,d)
            with self.assertRaisesRegex(ValueError,"INPUT_ESTIMATE_VINTAGE_MISMATCH"):
                build(root)

    def test_cost_bridge_does_not_assume_new_factory_explains_everything(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);fixture(root)
            c=json.loads((root/"evidence/v880/factory_ramp/9802_disclosed_cogs.json").read_text())
            o=cost_bridge(c)
            self.assertLess(o["contributors"]["direct_materials_million"]["gross_margin_contribution_pp"],0)
            self.assertLess(o["contributors"]["direct_labor_million"]["gross_margin_contribution_pp"],0)
            self.assertGreater(o["contributors"]["manufacturing_overhead_million"]["gross_margin_contribution_pp"],0)
            self.assertFalse(o["plant_level_utilization_verified"])
            self.assertFalse(o["cost_normalization_to_2027_verified"])

    def test_9802_main_model_gm_sensitivity_exact(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);_,base=fixture(root)
            expected=gm_hurdle(base,63)
            self.assertGreater(expected["required_2027_gm_pct_for_30pct"],expected["base_gross_margin_pct"])
            self.assertEqual(expected["required_2027_eps_for_30pct"],6.825)
            self.assertFalse(expected["required_margin_is_not_forecast_or_quality_PASS"] is False)
            mutated=copy.deepcopy(base);mutated["target_price"]+=20
            with self.assertRaisesRegex(ValueError,"MARGIN_PRICE_NOT_RECONCILED"):
                gm_hurdle(mutated,63)

    def test_9802_pdf_is_not_false_original_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);fixture(root)
            p=root/"evidence/v880/factory_ramp/9802_disclosed_cogs.json"
            d=json.loads(p.read_text());d["source"]["in_repository_original_pdf_archived"]=True;put(p,d)
            with self.assertRaisesRegex(ValueError,"COST_PDF_PROVENANCE_FLAGS_MISMATCH"):
                build(root)

if __name__=="__main__":
    unittest.main()
