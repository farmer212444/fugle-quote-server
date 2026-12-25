import json
import unittest
from pathlib import Path

from scripts.lean_value_inputs import (facts,reasons,review_list,ttm,number,FEATURE,
    MAX_PE,MIN_CASH_CONVERSION,MIN_ADV20,STOCK_COUNT,SECTOR_CAP,HOLDING_SESSIONS)
from tw_model_v880.return_search import parameters,select_portfolio,walk_forward

ROOT=Path(__file__).resolve().parents[1]
ASOF='2026-12-25T13:56:21+08:00'

def healthy(close=100):
    current=dict(basic_eps_ytd=7.5,net_income_ytd_k=750,operating_profit_ytd_k=800,revenue_ytd_k=1600)
    fy=dict(basic_eps_ytd=9,net_income_ytd_k=900,operating_profit_ytd_k=950,revenue_ytd_k=1800)
    same=dict(basic_eps_ytd=6,net_income_ytd_k=600,operating_profit_ytd_k=650,revenue_ytd_k=1400)
    quote=dict(close=close,turnover_ntd=40_000_000)
    f=facts(current,fy,same,dict(operating_cashflow_ytd_k=800),
            dict(operating_cashflow_ytd_k=1000),dict(operating_cashflow_ytd_k=650),
            quote,'電子',40_000_000,3)
    return f,quote

def row(code,industry,yield_pct):
    return dict(code=str(code),market='TWSE',name=str(code),industry=industry,
                feature_available_at=ASOF,features={FEATURE:yield_pct},
                adv20_ntd=50_000_000,recommendation_blocked=False,lean_exclusions=[])

class LeanRules(unittest.TestCase):
    def test_ttm_uses_ytd_bridge_and_no_missing_imputation(self):
        f,q=healthy()
        self.assertEqual(f['eps_ttm_indicative'],10.5)
        self.assertAlmostEqual(f['pe_ttm_indicative'],100/10.5)
        self.assertEqual(f['ocf_ttm_k'],1150)
        self.assertEqual(f['net_income_ttm_k'],1050)
        self.assertEqual(reasons(f,{},q),[])
        self.assertIsNone(ttm({'v':1},{'v':2},{},'v',3))
        self.assertEqual(ttm({'v':1},{},{},'v',4),1)
        self.assertIsNone(number(float('nan')))
        self.assertIsNone(number(True))

    def test_high_price_not_justified_by_healthy_growth(self):
        f,q=healthy(220)
        self.assertIn('PE_ABOVE_15',reasons(f,{},q))
        f['pe_ttm_indicative']=MAX_PE
        self.assertNotIn('PE_ABOVE_15',reasons(f,{},q))

    def test_risk_cash_growth_and_liquidity_are_hard_gates(self):
        f,q=healthy()
        for field,val,expected in [
                ('ocf_to_net_income',MIN_CASH_CONVERSION-.01,'CASH_CONVERSION_BELOW_80PCT_OR_UNKNOWN'),
                ('ocf_to_net_income',None,'CASH_CONVERSION_BELOW_80PCT_OR_UNKNOWN'),
                ('eps_ytd_yoy_pct',-1,'REVENUE_OPERATING_PROFIT_OR_EPS_NOT_NONDECLINING'),
                ('adv20_ntd',MIN_ADV20-1,'LIQUIDITY_BELOW_12M_OR_INCOMPLETE'),
                ('industry','金融保險業','SECTOR_UNKNOWN_OR_FINANCIAL_SPECIAL_MODEL')]:
            changed=dict(f,**{field:val})
            self.assertIn(expected,reasons(changed,{},q))
        self.assertIn('HIGH_INSIDER_SELL_REVIEW',reasons(f,{'insider_sell_overlay':{'tier':'HIGH_REVIEW'}},q))
        self.assertIn('KNOWN_GOVERNANCE_BLOCK',reasons(f,{'recommendation_blocked':True},q))
        self.assertIn('KNOWN_CAPITAL_STRUCTURE_REVIEW',reasons(f,{'equity_offering_overlay':{'status':'pending'}},q))
        self.assertIn('CURRENT_RISK_LEDGER_MISSING',reasons(f,None,q))
        self.assertEqual(reasons(f,{'insider_sell_overlay':None},q),[])

    def test_single_fixed_parameter_preserves_legacy_and_formal_threshold(self):
        def load(n):return json.loads((ROOT/'tw-market-data/config'/n).read_text())
        old=load('return_model_search_v1.json')
        new=load('return_model_search_lean_v2.json')
        self.assertEqual(len(parameters(old)),240)
        p,=parameters(new)
        self.assertEqual(p['weights'],{FEATURE:1})
        self.assertEqual((p['stock_count'],p['sector_cap'],p['holding_sessions'],p['minimum_adv20_ntd']),
                         (STOCK_COUNT,SECTOR_CAP,HOLDING_SESSIONS,MIN_ADV20))
        self.assertEqual(new['minimum_oos_periods'],old['minimum_oos_periods'])
        self.assertFalse(new['automatic_deployment'])

    def test_existing_selector_is_same_as_standalone_rank_and_respects_cap(self):
        p,=parameters(json.loads((ROOT/'tw-market-data/config/return_model_search_lean_v2.json').read_text()))
        rows=[row(i,['A','B','C','D','E','F'][i%6],100-i) for i in range(30)]
        rows[0]['lean_exclusions']=['PE_ABOVE_15']
        rows[0]['features'][FEATURE]=None
        selected=select_portfolio(rows,p,ASOF)
        self.assertTrue(selected['parameter_inputs_ready'])
        self.assertEqual([p['code'] for p in selected['positions']],[r['code'] for r in review_list(rows)])
        self.assertEqual(len(selected['positions']),15)
        self.assertTrue(all(sum(r['weight'] for r in selected['positions'] if r['industry']==s)<=SECTOR_CAP for s in 'ABCDEF'))
        self.assertEqual(selected['formal_Aplus_created'],0)

    def test_fixed_strategy_tests_first_verified_period_without_fit(self):
        policy=json.loads((ROOT/'tw-market-data/config/return_model_search_lean_v2.json').read_text())
        p,=parameters(policy)
        item=dict(net_return=-.1,stress_net_return=-.11,benchmark_net_return=.1,
                  stress_benchmark_net_return=.09,model_max_drawdown=.2,benchmark_max_drawdown=.1)
        record=dict(signal_at='2025-01-01T00:00:00+00:00',exit_at='2026-01-01T00:00:00+00:00',
                    first_verified_at='2026-01-02T00:00:00+00:00',holding_sessions=252,
                    outcomes={p['parameter_id']:item})
        r=walk_forward([record],[p],policy,ASOF)
        self.assertEqual(r['walk_forward_test_periods'],1)
        self.assertEqual(r['walk_forward_tests'][0]['net_return'],-.1)
        self.assertEqual(r['latest_training_pick']['status'],'FIXED_HYPOTHESIS_NO_TRAINING')
        self.assertFalse(r['evidence_supports_0050_edge'])
        self.assertEqual(r['formal_Aplus_created'],0)

    def test_reject_future_feature_and_allow_cash_for_sector_cap(self):
        p,=parameters(json.loads((ROOT/'tw-market-data/config/return_model_search_lean_v2.json').read_text()))
        rows=[row(i,'A',100-i) for i in range(20)]
        s=select_portfolio(rows,p,ASOF)
        self.assertEqual(len(s['positions']),3)
        self.assertAlmostEqual(s['cash_weight'],.8)
        rows[0]['feature_available_at']='2026-12-26T00:00:00+08:00'
        with self.assertRaisesRegex(ValueError,'FUTURE_FEATURE'):
            select_portfolio(rows,p,ASOF)

if __name__=='__main__':unittest.main()
