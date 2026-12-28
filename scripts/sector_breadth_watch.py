#!/usr/bin/env python3
"""Price-only sector research watch, independent of valuation/certification."""
import argparse
import collections
import datetime as dt
import gzip
import hashlib
import json
import math
from pathlib import Path
import statistics
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from scripts.run_research_pipeline import atomic_json

def load(path, receipts):
    raw = path.read_bytes()
    receipts[str(path)] = hashlib.sha256(raw).hexdigest()
    return json.loads(gzip.decompress(raw) if path.suffix == '.gz' else raw)

def positive(v):
    return type(v) in (int,float) and math.isfinite(v) and v > 0

def quotes(rows, day):
    out = {}
    for row in rows:
        key = (row['market'], row['code'])
        if row['date'] != day or key in out:
            raise ValueError('QUOTE_DATE_OR_IDENTITY_CONFLICT')
        out[key] = row['close'] if positive(row.get('close')) else None
    return out

def scan(groups, snapshots, statuses=None):
    """Signals use six common observed snapshots, never a later quote."""
    if len(snapshots) != 6:
        raise ValueError('SIX_COMMON_SNAPSHOTS_REQUIRED')
    statuses = statuses or {}
    current = snapshots[-1]
    def ret(key, start):
        a,b = snapshots[start].get(key),current.get(key)
        return 100*(b/a-1) if positive(a) and positive(b) else None
    r1 = {k:ret(k,-2) for k in current}
    r5 = {k:ret(k,0) if all(positive(s.get(k)) for s in snapshots) else None
          for k in current}
    broad = [v for v in r1.values() if v is not None]
    median = statistics.median(broad) if broad and len(broad)/max(1,len(current)) >= .8 else None
    results=[]
    for label, members in sorted(groups.items()):
        observed = [k for k in members if r1.get(k) is not None]
        hits = [k for k in observed if r1[k]>=7]
        # Absolute breadth AND share of group, not a large industry's sheer headcount.
        active = (len(members)>=3 and len(observed)/len(members)>=.8
                  and len(hits)>=3 and len(hits)/len(observed)>=.2)
        laggards=[]
        if active:
            for k in sorted(observed):
                if r5[k] is not None and r5[k]<5 and r1[k]<7:
                    laggards.append(dict(market=k[0],code=k[1],r1_pct=round(r1[k],3),
                        r5_pct=round(r5[k],3),valuation_status=statuses.get(k,'UNKNOWN'),
                        research_only=True))
        results.append(dict(group=label,members=len(members),observed=len(observed),
            strong_count=len(hits),strong_codes=[k[1] for k in sorted(hits)],
            active=active,laggards=laggards))
    defensive=[dict(market=k[0],code=k[1],r1_pct=round(v,3),
                   valuation_status=statuses.get(k,'UNKNOWN'))
               for k,v in r1.items() if median is not None and median<=-2 and v is not None and v>=3]
    return dict(groups=results,market_median_return_pct=median,
                market_median_is_not_index_return=True,defensive_watch=defensive,
                latest_snapshot_count=len(current),daily_covered=len(broad),
                five_observation_covered=sum(v is not None for v in r5.values()))

def build(root, asof=None):
    root=Path(root); receipts={}
    manifest=load(root/'prices/latest_manifest.json',receipts)
    live=asof is None
    asof=asof or manifest['date']
    dt.date.fromisoformat(asof)
    if live and manifest['date'] != asof:
        raise ValueError('MANIFEST_DATE_CONFLICT')
    all_paths=sorted((root/'prices').glob('????-??-??.json'))
    if live and all_paths and all_paths[-1].stem>asof:
        raise ValueError('MANIFEST_LAGS_AVAILABLE_SNAPSHOT')
    paths=[p for p in all_paths if p.stem<=asof][-6:]
    if len(paths)!=6 or paths[-1].stem!=asof:
        raise ValueError('REFERENCE_SNAPSHOTS_MISSING')
    days=[p.stem for p in paths]
    snapshots=[quotes(load(p,receipts),p.stem) for p in paths]
    groups=collections.defaultdict(set)
    identities={}
    for market in ('TWSE','TPEX'):
        path=root/'evidence/v880/raw'/('capital_'+market+'_master.gz')
        for row in load(path,receipts):
            code=row.get('公司代號',row.get('SecuritiesCompanyCode'))
            industry=row.get('產業別',row.get('SecuritiesIndustryCode'))
            key=(market,code)
            if key in identities:
                raise ValueError('DUPLICATE_MASTER_ID')
            identities[key]=row.get('公司簡稱',row.get('CompanyAbbreviation'))
            if industry and key in snapshots[-1]:
                groups['official_industry_'+str(industry)].add(key)
    theme=load(root/'config/sector_breadth_watch_v1.json',receipts)
    for label,codes in theme['themes'].items():
        groups['research_theme_'+label]=set(k for k in snapshots[-1] if k[1] in codes)
    statuses={}; model_day=None; model_vintage=None
    if live:
        model=load(root/'rankings/latest_research.json',receipts)
        model_day=model['asof_price_date']
        model_vintage=model['estimate_vintage']
        if model_day>asof:
            raise ValueError('MODEL_FROM_FUTURE')
        statuses={(r['market'],r['code']):r['status'] for r in model['all_model_row_summary']}
    result=scan(groups,snapshots,statuses)
    result.update(schema='SECTOR_BREADTH_RESEARCH_V1',status='COMPLETED_RESEARCH',price_date=asof,
        observed_dates=days,latest_manifest_date=manifest['date'],
        model_price_date=model_day,model_estimate_vintage=model_vintage,
        model_stale=model_day<asof if model_day is not None else None,
        unclassified_count=sum(k not in identities for k in snapshots[-1]),
        research_only=True,formal_Aplus_added=0,trade_signals_created=0,
        corporate_actions_verified=False,full_session_calendar_verified=False,
        historical_membership_PIT_verified=False,
        mode='PROSPECTIVE_WATCH' if live else 'RETROSPECTIVE_REPLAY_CURRENT_MEMBERSHIP',
        source_sha256=receipts)
    for group in result['groups']:
        for item in group['laggards']:
            item['name']=identities.get((item['market'],item['code']))
    for item in result['defensive_watch']:
        item['name']=identities.get((item['market'],item['code']))
    return result

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--data-root',default='tw-market-data')
    p.add_argument('--asof',help='Retrospective replay, never overwrites live report')
    args=p.parse_args()
    try:
        report=build(args.data_root,args.asof)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        if args.asof:
            raise
        report=dict(schema='SECTOR_BREADTH_RESEARCH_V1',status='DATA_ERROR',
            observed_at=dt.datetime.now(dt.timezone.utc).isoformat(),
            error=str(exc)[:250],research_only=True,groups=[],defensive_watch=[],
            formal_Aplus_added=0,trade_signals_created=0)
    if not args.asof:
        atomic_json(Path(args.data_root)/'rankings/latest_sector_breadth_watch.json',report)
    print(json.dumps({k:v for k,v in report.items() if k not in ('source_sha256','groups','defensive_watch')},ensure_ascii=False))
    print(json.dumps([g for g in report['groups'] if g['active']],ensure_ascii=False))

if __name__=='__main__':
    main()
