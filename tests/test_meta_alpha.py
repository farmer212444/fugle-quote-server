import unittest
from scripts.meta_alpha import revisions,rerank
from tw_model_v880.experiments import compare_models


class Meta(unittest.TestCase):
    def test_method_and_target(self):
        a=dict(model='a',date='2026-12-24',vintage='2026-12-25',target='2027',eps={'a/1':['甲',1,'m','x']})
        b=dict(a,date='2026-12-31',vintage='2027-01-01',eps={'a/1':['甲',1.2,'m','y']})
        self.assertEqual(len(revisions(a,b)[0]),1)
        self.assertEqual(revisions(a,dict(b,target='2028')),([],0))
        self.assertEqual(revisions(a,dict(b,eps={'a/1':['甲',1.2,'other','y']})),([],0))
        with self.assertRaises(ValueError):
            revisions(b,a)

    def test_unchanged_input_or_negative_base_is_not_an_upgrade(self):
        a=dict(model='a',date='2026-12-24',vintage='2026-12-25',target='2027',eps={'a/1':['甲',1,'m','x']})
        b=dict(a,date='2026-12-31',vintage='2027-01-01',eps={'a/1':['甲',1.2,'m','x']})
        self.assertFalse(revisions(a,b)[0])
        a['eps']['a/1'][1]=-1
        self.assertEqual(revisions(a,b),([],0))

    def test_oneoff_changes_rank_without_rewriting_input(self):
        def row(code,eps):
            return dict(market='TWSE',code=code,industry='S',lean_exclusions=[],
                        features={'reported_earnings_yield_pct':eps*5},
                        lean_facts=dict(reference_close=20,eps_ttm_indicative=eps))
        rows=[row('2605',4),row('0002',3)]
        s=dict(lean_screen_audit=rows,lean_screen_meta={'financial_period':'2026-Q3'},
               current_research_screens=dict(screens=[dict(positions=rows,inputs_ready=True,family='lean_value',
                                               parameter=dict(stock_count=15,sector_cap=.25))]))
        evidence=dict(period='2026-Q3',filings=[dict(code='2605',pretax=100,basic_eps=3,selected_disposal_gain=50)])
        old,new,adj=rerank(s,evidence)
        self.assertEqual(old[0]['code'],'2605')
        self.assertEqual(new[0]['code'],'0002')
        self.assertEqual(adj['2605']['eps'],2.5)
        self.assertEqual(rows[0]['lean_facts']['eps_ttm_indicative'],4)
        evidence['period']='2025-Q3'
        self.assertEqual(rerank(s,evidence)[2],{})

    def test_trial_correction_still_needs_evidence(self):
        self.assertEqual(compare_models([],trials=51)['status'],'INSUFFICIENT_BOOTSTRAP_DRAWS_FOR_TRIAL_CORRECTION')
        r=compare_models([],trials=51,draws=400*51)
        self.assertEqual(r['status'],'AWAITING_INDEPENDENT_OOS_DATES')
        self.assertFalse(r['promotion_eligible'])
