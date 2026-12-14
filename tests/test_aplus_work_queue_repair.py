"""Regression checks: A+ evidence triage must advance without inventing PASS."""
import copy
import unittest

from scripts.research_work_queue import build_queue, render
from tw_model_v880.evidence import GATES


class AplusQueueRepairTests(unittest.TestCase):
    def make_inputs(self):
        research=dict(model='TEST',estimate_vintage='2026-11-07T21:00:00+08:00',
                      asof_price_date='2026-11-06',model_code_sha256='a'*64,
                      target_date='2027-12-31')
        def issuer(code,upside,source_gate=None):
            stages={}
            for name in GATES:
                stage=('SOURCE_CAPTURED' if name==source_gate else
                       'REVIEW_PENDING' if name=='out_of_sample_validation' else
                       'MIRROR_CAPTURED')
                stages[name]=dict(stage=stage,decision='PENDING',formal_pass=False,
                    scope='TEST',required_evidence='TEST',invalidates_on='TEST',
                    reason='NOT YET REVIEWED')
            return dict(code=code,market='TWSE',financial_period='2026-Q2',
                        name=code,formal_Aplus=False,research_upside_pct=upside,
                        gate_stage=stages)
        progress={k:research[k] for k in ('model','estimate_vintage','asof_price_date')}
        progress['issuer_diagnostics']=[
            issuer('6206',57.6,'original_eight_quarter_statements'),
            issuer('9802',-16.4,'original_eight_quarter_statements'),
            issuer('2330',58.1),
        ]
        return progress,research

    def test_five_focus_issuers_use_explicit_review_order_not_price_order(self):
        progress,research=self.make_inputs()
        template=progress['issuer_diagnostics'][0]
        for code,upside in [('2317',5.0),('2376',10.0),('1111',150.0)]:
            item=copy.deepcopy(template)
            item.update(code=code,name=code,research_upside_pct=upside)
            progress['issuer_diagnostics'].append(item)
        report=build_queue(progress,research)
        self.assertEqual([r['code'] for r in report['issuer_jobs']],
                         ['2317','6206','2330','2376','9802','1111'])
        self.assertEqual(report['certificates_issued'],0)
        self.assertEqual(report['formal_gate_decisions_changed'],0)
        self.assertNotIn('2376',[r['code'] for r in report['aplus_repair']['verification_priority']])

    def test_captured_originals_are_reviewed_instead_of_recollected(self):
        progress,research=self.make_inputs()
        original=copy.deepcopy(progress)
        report=build_queue(progress,research)
        issuer=next(x for x in report['issuer_jobs'] if x['code']=='6206')
        self.assertEqual(issuer['next_issuer_gate'],'original_eight_quarter_statements')
        self.assertEqual(issuer['next_issuer_action'],
                         'REVIEW_ARCHIVED_SOURCE_AND_COMPLETE_SIGNOFF')
        self.assertEqual(issuer['review_ready_original_gate_count'],1)
        self.assertEqual(report['aplus_repair']['price_qualified_research_issuers'],2)
        self.assertEqual(report['aplus_repair']['original_captured_review_pending_issuers'],1)
        self.assertEqual(report['aplus_repair']['review_ready_gate_issues'],1)
        self.assertNotIn('9802',[x['code'] for x in report['aplus_repair']['verification_priority']])
        self.assertEqual(report['certificates_issued'],0)
        self.assertEqual(progress,original)
        markdown=render(report)
        self.assertIn('核閱已封存原件',markdown)
        self.assertIn('共同策略阻礙',markdown)
        self.assertNotIn('PASS已自動核發',markdown)

    def test_share_and_turnover_summaries_do_not_count_as_reviewed_originals(self):
        progress,research=self.make_inputs()
        row=next(x for x in progress['issuer_diagnostics'] if x['code']=='2330')
        for name in ('fully_diluted_shares','tradability'):
            row['gate_stage'][name]['stage']='SOURCE_CAPTURED'
        report=build_queue(progress,research)
        job=next(x for x in report['issuer_jobs'] if x['code']=='2330')
        self.assertEqual(job['source_advanced_gate_count'],2)
        self.assertEqual(job['review_ready_original_gate_count'],0)
        self.assertEqual(job['next_issuer_action'],'VERIFY_CAPITAL_DILUTION_TERMS')
        self.assertEqual(report['aplus_repair']['source_advanced_gate_issues'],3)
        self.assertIn('補可轉債',render(report))
        self.assertEqual(report['formal_gate_decisions_changed'],0)

    def test_tsmc_partial_issuer_pdf_window_is_not_review_ready_or_formal_aplus(self):
        progress,research=self.make_inputs()
        source=next(x for x in progress['issuer_diagnostics'] if x['code']=='2330')
        source['gate_stage']['original_eight_quarter_statements']['stage']='SOURCE_CAPTURED'
        source['durable_original_archive']=dict(coverage=dict(
            required_quarters=['2024-Q3','2024-Q4','2025-Q1'],
            found_quarters=['2024-Q4'],
            missing_quarters=['2024-Q3','2025-Q1'],
            full_original_pdf_content_reviewed=False))
        report=build_queue(progress,research)
        row=next(x for x in report['issuer_jobs'] if x['code']=='2330')
        self.assertEqual(row['next_issuer_action'],'CAPTURE_MISSING_QUARTER_ORIGINALS')
        self.assertEqual(row['review_ready_original_gate_count'],0)
        self.assertEqual(row['original_quarter_coverage']['archived'],1)
        self.assertEqual(row['original_quarter_coverage']['missing_quarters'],
                         ['2024-Q3','2025-Q1'])
        status=report['tsmc_aplus_research_status']
        self.assertEqual(status['price_lane'],'A_PLUS_PRICE_ONLY')
        self.assertFalse(status['formal_Aplus'])
        self.assertEqual(status['company_gates_passed'],0)
        self.assertEqual(status['company_gates_pending'],12)
        self.assertEqual(status['strategy_oos_gate_decision'],'PENDING')
        text=render(report)
        self.assertIn('A+價格候選（研究限定）',text)
        self.assertIn('1/3季封存',text)
        self.assertIn('補齊缺少季度',text)
        self.assertIn('否（未完成正式證據認證）',text)

    def test_inconsistent_issuer_archive_quarter_coverage_fails_closed(self):
        progress,research=self.make_inputs()
        source=next(x for x in progress['issuer_diagnostics'] if x['code']=='2330')
        source['durable_original_archive']=dict(coverage=dict(
            required_quarters=['2024-Q3','2024-Q4'],
            found_quarters=['2024-Q4'],
            missing_quarters=[]))
        with self.assertRaisesRegex(ValueError,'COVERAGE_INCONSISTENT'):
            build_queue(progress,research)

    def test_sec_english_report_corroboration_never_substitutes_for_issuer_review(self):
        progress,research=self.make_inputs()
        sec=dict(schema='TSMC_SEC_6K_SOURCE_ARCHIVE_V1',issuer='2330',
                 formal_gate_pass=False,expected_sec_exhibits=7,
                 sec_translated_exhibits_verified=7,
                 archived_quarters=['2024-Q3','2025-Q1','2025-Q2','2025-Q3',
                                    '2025-Q4','2026-Q1','2026-Q2'],source_errors=[])
        original=copy.deepcopy(progress)
        report=build_queue(progress,research,sec_archive=sec)
        tsmc=report['tsmc_aplus_research_status']
        self.assertEqual(tsmc['sec_6k_corroboration']['translated_exhibit_quarters_archived'],7)
        self.assertFalse(tsmc['formal_Aplus'])
        self.assertEqual(tsmc['company_gates_passed'],0)
        self.assertIn('仍須與中文原件勾稽',render(report))
        self.assertEqual(progress,original)
        invalid=copy.deepcopy(sec);invalid['sec_translated_exhibits_verified']=8
        with self.assertRaisesRegex(ValueError,'COVERAGE_INCONSISTENT'):
            build_queue(progress,research,sec_archive=invalid)
        invalid=copy.deepcopy(sec);invalid['formal_gate_pass']=True
        with self.assertRaisesRegex(ValueError,'UNTRUSTED_SEC_SOURCE_REPORT'):
            build_queue(progress,research,sec_archive=invalid)

    def test_partial_issuer_details_are_reconciled_with_full_market(self):
        progress,research=self.make_inputs()
        progress.update(tracked_issuer_count=6,
                        model_evaluated_issuer_count=4,
                        not_evaluated_issuer_count=2,
                        high_upside_research_candidates=2,
                        formally_certified_Aplus_in_report=0)
        report=build_queue(progress,research)
        scope=report['universe_coverage']
        self.assertEqual(scope['total_tracked'],6)
        self.assertEqual(scope['detailed_issuer_diagnostics'],3)
        self.assertEqual(scope['remaining_without_detailed_diagnostic'],3)
        self.assertEqual(scope['count_scope'],'DETAIL_ONLY_NOT_FULL_MARKET')
        from tw_model_v880.readiness_lanes import render_readiness_report
        page=dict(model=report['model'],estimate_vintage=report['estimate_vintage'],
                  asof_price_date=report['asof_price_date'],
                  counts=report['decision_lanes_summary'],
                  universe_coverage=scope,
                  issuers=[x['independent_decision_lanes'] for x in report['issuer_jobs']])
        text=render_readiness_report(page)
        self.assertIn('模型全市場追蹤 6 家',text)
        self.assertIn('本表僅逐股詳細列出 3 家',text)
        self.assertIn('全市場正式A+ 0 家',text)

    def test_partial_issuer_coverage_inconsistent_or_incomplete_fails_closed(self):
        progress,research=self.make_inputs()
        progress.update(tracked_issuer_count=6,
                        model_evaluated_issuer_count=4,
                        not_evaluated_issuer_count=2,
                        high_upside_research_candidates=2,
                        formally_certified_Aplus_in_report=0)
        invalid=copy.deepcopy(progress)
        invalid['not_evaluated_issuer_count']=1
        with self.assertRaisesRegex(ValueError,'UNIVERSE_COVERAGE_RECONCILIATION_FAILED'):
            build_queue(invalid,research)
        invalid=copy.deepcopy(progress)
        invalid['high_upside_research_candidates']=3
        with self.assertRaisesRegex(ValueError,'UNIVERSE_COVERAGE_RECONCILIATION_FAILED'):
            build_queue(invalid,research)
        invalid=copy.deepcopy(progress)
        del invalid['model_evaluated_issuer_count']
        with self.assertRaisesRegex(ValueError,'UNIVERSE_COVERAGE_INCOMPLETE'):
            build_queue(invalid,research)

    def test_oos_is_shared_and_cannot_be_mistaken_for_captured_original(self):
        progress,research=self.make_inputs()
        row=progress['issuer_diagnostics'][0]
        for name in GATES:
            if name!='out_of_sample_validation':
                row['gate_stage'][name].update(
                    decision='PASS',formal_pass=True,stage='FORMAL_PASS')
        report=build_queue(progress,research)
        job=next(x for x in report['issuer_jobs'] if x['code']=='6206')
        self.assertIsNone(job['next_issuer_gate'])
        self.assertEqual(job['passed_gate_count'],12)
        self.assertEqual(job['unresolved_gate_count'],1)
        self.assertEqual(report['aplus_repair']['high_upside_gate_pending_counts']['out_of_sample_validation'],2)
        self.assertFalse(job['formal_Aplus'])
        self.assertEqual(report['formal_gate_decisions_changed'],0)


if __name__=='__main__':
    unittest.main()
