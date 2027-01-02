"""Read-only report on current candidates. No strategy, order or certification writes."""
from pathlib import Path
from datetime import date,datetime,timezone,timedelta
from collections import Counter
import json,hashlib,math,gzip
from scripts.lean_value_inputs import FEATURE,review_list,MAX_PE

ROOT=Path('tw-market-data/rankings')
WATCH=('9802','2376','6206','2330','2317')
DATEFMT=timezone(timedelta(hours=8))

def sha(raw):
    return hashlib.sha256(raw).hexdigest()

def required(ok,msg):
    if not ok:
        raise ValueError(msg)

def positive(x):
    return type(x) in (int,float) and math.isfinite(x) and x>0

def snapshot(full):
    data={}
    for r in full['all_model_rows']:
        b=r.get('forecast_binding') or {}
        eps=(r.get('base') or {}).get('eps')
        if not (r.get('rankable') is True and r.get('recommendation_blocked') is False
                and positive(eps) and r.get('price_date')==full['asof_price_date']
                and b.get('target_date')==full['target_date'] and b.get('forecast_method_sha256')
                and b.get('forecast_input_sha256')):
            continue
        key=r['market']+'/'+r['code']
        required(key not in data,'DUPLICATE_FORECAST')
        data[key]=[r['name'],eps,b['forecast_method_sha256'],b['forecast_input_sha256']]
    return dict(date=full['asof_price_date'],target=full['target_date'],model=full['model'],
                vintage=full['estimate_vintage'],eps=data)

def revisions(old,now):
    if not old or old['target']!=now['target'] or old['model']!=now['model']:
        return [],0
    required(old['date']<now['date'] and old['vintage']<now['vintage'],'VINTAGE_ORDER')
    result=[]
    n=0
    for key,(name,eps,method,inputs) in now['eps'].items():
        prior=old['eps'].get(key)
        if not prior or not positive(prior[1]) or not method or method!=prior[2] or name!=prior[0]:
            continue
        n+=1
        if inputs!=prior[3] and round(eps,2)>round(prior[1],2):
            result.append(dict(code=key.split('/')[1],name=name,old=prior[1],new=eps,pct=100*(eps/prior[1]-1)))
    return sorted(result,key=lambda r:(-r['pct'],r['code']))[:10],n

def rerank(search,evidence):
    screen=search['current_research_screens']['screens'][0]
    required(screen['inputs_ready'] and screen['family']=='lean_value' and
             screen['parameter']['stock_count']==15 and screen['parameter']['sector_cap']==.25,
             'SCREEN_MISMATCH')
    pool=[x for x in search['lean_screen_audit'] if x['lean_exclusions']==[]]
    required([r['code'] for r in review_list(pool)]==[r['code'] for r in screen['positions']],
             'BASELINE_MISMATCH')
    gains={r['code']:r for r in evidence['filings'] if positive(r.get('selected_disposal_gain'))}
    seen={}
    adjusted=[]
    for row in pool:
        f=row['lean_facts']
        e=f['eps_ttm_indicative']
        item=gains.get(row['code'])
        if item and row['market']=='TWSE' and search['lean_screen_meta']['financial_period']==evidence['period']:
            required(0<item['selected_disposal_gain']<item['pretax'],'BAD_GAIN')
            # Proportional attribution, not a reported after-tax gain or an annual forecast.
            e-=item['basic_eps']*item['selected_disposal_gain']/item['pretax']
            seen[row['code']]=dict(eps=e,pe=f['reference_close']/e if e>0 else None)
        if e>0 and f['reference_close']/e<=MAX_PE:
            adjusted.append(dict(row,features={FEATURE:100*e/f['reference_close']}))
    return screen['positions'],review_list(adjusted),seen

def calculate(full,search,inst,evidence,prior):
    for x in [search,inst]:
        required(all(full[k]==x[k] for k in ('model','asof_price_date','estimate_vintage')),'MIXED_SNAPSHOT')
    required(full['price_freshness']['equity_source_may_be_stale'] is False,'STALE_FLAG')
    snap=snapshot(full)
    upgrades,n=revisions(prior,snap)
    base,variant,gains=rerank(search,evidence)
    index={r['code']:r for r in full['all_model_rows']}
    required(len(index)==len(full['all_model_rows']),'NONUNIQUE_CODES')
    def detail(code):
        r=index[code]
        ok=r['rankable'] and r.get('recommendation_blocked') is False and r.get('price_date')==snap['date']
        return dict(code=code,name=r['name'],close=r.get('reference_close'),
                    eps=(r.get('base') or {}).get('eps') if ok else None,
                    upside=r.get('scenario_upside_pct') if ok else None,
                    downside=(r.get('bear') or {}).get('price_upside_pct') if ok else None,
                    blocked=r.get('exclusion_reasons'),flags=r.get('warning_flags',[]))
    formal=[detail(c) for c,r in index.items() if r.get('formal_Aplus') is True]
    required(len(formal)==full['formal_Aplus_count'],'A_PLUS_COUNT')
    comparison=Counter(t['status'] for t in inst['model_competition'])
    windows=[{k:r[k] for k in ('holding_sessions','verified_return_periods','walk_forward_test_periods',
              'evidence_supports_0050_edge')} for r in search['horizon_reports']]
    result=dict(date=snap['date'],target=snap['target'],vintage=snap['vintage'],model=snap['model'],
                official=formal,baseline=[x['code'] for x in base],disposal_sensitivity=gains,
                alternative=[x['code'] for x in variant],top=[detail(x['code']) for x in variant[:10]],
                watch=[detail(c) if c in index else dict(code=c,name='無資料') for c in WATCH],
                compared=n,previous=prior['date'] if prior else None,revisions=upgrades,
                competition=comparison,benchmark=windows,automatic_deployment=False,
                expected_return=None,orders=0)
    return result,snap

def fmt(x,percent=False):
    if x is None:return '待核'
    return f'{x:+.1f}%' if percent else f'{x:.2f}'

def render(r):
    lines=['# Meta-Alpha 台股研究',f"收盤 {r['date']} ｜ 目標 {r['target']} ｜ {r['model']}",
           '', '正式 A+　'+('、'.join(x['code']+' '+x['name'] for x in r['official']) or '0 檔'),
           '', '## 研究前十名', '依近四季盈餘殖利率排序，沿用十五檔組合的產業限制。']
    if r['disposal_sensitivity']:
        lines+=['只對下列已有指定處分金額的公司試算，按處分利益占稅前淨利比率估計每股影響。其他公司未全面剔除一次性收益。',
                '、'.join(c+' 試算本益比 '+fmt(x['pe']) for c,x in r['disposal_sensitivity'].items())]
    for label,rows in [('',r['top']),('## 追蹤股風險',r['watch'])]:
        lines += ['',label,'','|公司|收盤|目標年度 EPS|基本價差|悲觀價差|','|---|---:|---:|---:|---:|']
        for x in rows:
            lines.append('|'+x['code']+' '+x['name']+'|'+'|'.join(fmt(x.get(k),k in ('upside','downside'))
                         for k in ('close','eps','upside','downside'))+'|')
    lines+=['','價差未含息，情境未校準。處分調整只用於排序，未改寫預測。追蹤清單未套用持股數量。',
            '', '## 模型 EPS 上修前十名',f"比較日 {r['previous'] or '待累積'}，同目標及方法可比 {r['compared']} 家。"]
    for x in r['revisions']:
        lines.append(f"- {x['code']} {x['name']}　{fmt(x['old'])} → {fmt(x['new'])}（{fmt(x['pct'],True)}）")
    if not r['revisions']:lines.append('本期無可列示上修。')
    lines+=['','## 驗證進度']
    for b in r['benchmark']:
        lines.append(f"持有 {b['holding_sessions']} 交易日，已驗證 {b['verified_return_periods']} 期，樣本外 {b['walk_forward_test_periods']} 期。"+
                     ('達到既有 0050 比較門檻。' if b['evidence_supports_0050_edge'] else '尚未證明優於 0050。'))
    lines+=['','未變更正式模型或產生委託單。']
    return '\n'.join(lines)+'\n'

def run(out=Path('research/meta_alpha')):
    manifest=json.loads((ROOT/'latest_research.json').read_bytes())
    raw=(ROOT/'v880_full_results.json.gz').read_bytes()
    required(sha(raw)==manifest['full_results']['sha256'],'FULL_HASH')
    full=json.loads(gzip.decompress(raw))
    required(all(full[k]==manifest[k] for k in ('model','estimate_vintage','asof_price_date','target_date')),'MANIFEST_MIX')
    day=date.fromisoformat(full['asof_price_date'])
    now=datetime.now(DATEFMT).date()
    required(0<=(now-day).days<=10,'INVALID_OR_OLD_PRICE_DATE')
    search,inst=[json.loads((ROOT/f'latest_{name}.json').read_bytes()) for name in ('return_model_search','institutional')]
    required(not search['feature_source_errors'] and search['lean_screen_meta']['observed_window_complete'],'INCOMPLETE_SCREEN')
    archive=out/'history'
    archive.mkdir(parents=True,exist_ok=True)
    files=sorted(archive.glob('????-??-??.json'))
    required(not files or files[-1].stem<=str(day),'DATE_REGRESSION')
    older=[p for p in files if p.stem<str(day)]
    # Fixed weekly lookback. Prefer the nearest earlier close on holidays.
    ref=[p for p in older if 7<=(day-date.fromisoformat(p.stem)).days<=14]
    prior=json.loads(ref[-1].read_bytes())['snapshot'] if ref else None
    evidence=json.loads(Path('research/20261229_five/inputs.json').read_bytes())
    required(day>=date.fromisoformat(evidence['asof_price_date']),'EVIDENCE_NOT_AVAILABLE')
    r,snap=calculate(full,search,inst,evidence,prior)
    r['source_sha256']=sha(raw)
    record=archive/(str(day)+'.json')
    if not record.exists():
        record.write_text(json.dumps(dict(snapshot=snap,source=sha(raw),baseline=r['baseline'],
             alternative=r['alternative'],disposal_sensitivity=r['disposal_sensitivity'],
             observed_at=datetime.now(timezone.utc).isoformat(),prospective_verified=False),
             ensure_ascii=False,allow_nan=False)+'\n')
    (out/'latest.json').write_text(json.dumps(r,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
    (out/'latest.md').write_text(render(r))
    print(render(r))

if __name__=='__main__':
    run()
