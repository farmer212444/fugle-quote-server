import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from scripts.annual_validation_review import issuer_worklist
from tw_model_v880.backtest import live_backtest_status

ASOF = '2026-12-25T10:00:00+08:00'
GATES = ['point_in_time','out_of_sample_validation']


class Reviewed(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.doc = dict(schema='REVIEWED_PIT_WINDOWS_V1',issuer='1234',financial_period='2026-Q3',
                        forecast_method_sha256='a'*64,benchmark='0050',holding_sessions=252,
                        frozen_before_signal=True,historical_universe_verified=True,
                        fees_tax_slippage_included=True,corporate_actions_verified=True,
                        complete_outcomes_including_losses=True,windows=[
                            dict(signal_at='2024-01-02T09:00:00+08:00',exit_at='2025-01-16T13:30:00+08:00',
                                 net_return=-.2,benchmark_net_return=.05)])
        self.source = dict(url='https://example.org/report',archive_path='oos.json',
                           role='reviewed_net_windows',available_at=ASOF,origin_authenticated=True)
        self.save()
        gate = dict(issuer='1234', financial_period='2026-Q3',status='PASS',reviewed_by='test',
                    original_archive_sha256_recomputed=True,human_source_identity_review_documented=True,
                    method='fixture',available_at=ASOF,checked_at=ASOF,expires_at='2026-12-31T00:00:00Z',
                    sources=[self.source])
        self.row = dict(code='1234',rankable=True,financial_period='2026-Q3',
                        gates={k:dict(gate) for k in GATES},forecast_binding=dict(forecast_method_sha256='a'*64),
                        certification=dict(gates_passed=GATES))
    def save(self):
        raw=json.dumps(self.doc).encode()
        (self.root/'oos.json').write_bytes(raw)
        self.source['sha256']=hashlib.sha256(raw).hexdigest()

    def status(self,*more):
        return live_backtest_status([self.row,*more],root=self.root,asof=ASOF)

    def test_keep_losses_and_partial(self):
        self.assertEqual(self.status()['performance']['by_issuer'][0]['mean_net_return'],-.2)
        s=self.status(dict(code='9999',rankable=True))
        self.assertIsNone(s['performance'])
        self.assertEqual(s['reviewed_issuers'],1)
        self.assertIsNone(s['estimated_hit_rate'])

    def test_changed_hash_and_expiry(self):
        (self.root/'oos.json').write_text('{}')
        self.assertIsNone(self.status()['performance'])
        self.save()
        self.row['gates'][GATES[0]]['expires_at']='2026-01-01T00:00:00Z'
        self.assertIsNone(self.status()['performance'])

    def test_wrong_method_and_future(self):
        self.doc['forecast_method_sha256']='b'*64
        self.save()
        self.assertIsNone(self.status()['performance'])
        self.doc['forecast_method_sha256']='a'*64
        self.doc['windows'][0]['exit_at']='2027-01-01T00:00:00Z'
        self.save()
        self.assertIsNone(self.status()['performance'])

    def test_unverified_or_failed(self):
        self.row['certification']={}
        self.assertIsNone(self.status()['performance'])
        self.row['certification']['gates_failed']=GATES
        self.assertEqual(self.status()['failed_issuer_codes'],['1234'])

    def test_queue(self):
        meta=dict(model='test',estimate_vintage=ASOF,asof_price_date='2026-12-24')
        full=dict(meta,policy={'Aplus_price_upside_pct':30},all_market_research=[])
        progress=dict(meta,issuer_diagnostics=[],high_upside_research_candidates=22)
        for i in range(22):
            ident=dict(code=str(1000+i),market='TWSE',financial_period='2026-Q3')
            full['all_market_research'].append(dict(ident,rankable=True,name='test',recommendation_blocked=i==21,
                base=dict(price_upside_pct=30+i),certification=dict(gates_failed=[],gates_passed=[],gates_pending=['x'])))
            progress['issuer_diagnostics'].append(dict(ident,still_pending_gates=['x'],formally_passed_gates=[],
                formally_failed_gates=[],gate_stage={'x':dict(stage='REVIEW_PENDING',reason='test',required_evidence='test')}))
        result=issuer_worklist(full,progress)
        self.assertEqual(result['candidate_count'],22)
        self.assertEqual(len(result['first20']),20)
        self.assertEqual(result['first20'][0],'1020')
        progress['estimate_vintage']='stale'
        self.assertEqual(issuer_worklist(full,progress)['queue'],[])

    def test_review_pack_carries_source_role(self):
        from scripts.v891_gate_certification import validate_review_pack
        from tw_model_v880.evidence import timestamp, certify
        gates=self.row['gates']
        for g in gates.values():
            g.update(method='Check all synthetic windows',review_completed=True,
                     reviewer_id='fixture',review_note='Synthetic source contract check',
                     source_identity_reviewed=True)
        pack=dict(code='1234',financial_period='2026-Q3',gates=gates)
        verified=validate_review_pack(pack,Path('1234.json'),self.root,timestamp(ASOF),'2026-Q3')
        self.row['gates']=verified['gates']
        self.row['certification']=certify('1234',50,None,verified['gates'],ASOF,'2026-Q3')
        self.assertEqual(self.status()['reviewed_issuers'],1)
        self.assertFalse(self.row['certification']['formal_Aplus'])
