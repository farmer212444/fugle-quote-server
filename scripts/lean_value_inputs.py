"""Observed value and cash-backed profitability screen, not a forecast.

The archived public financial aggregates are current-data inputs, not an
independently timestamped history. No historical replay is permitted here.
"""
import datetime as dt
import hashlib
import json
import math
import re
import statistics
from collections import Counter
from pathlib import Path

MAX_PE = 15.0
MIN_CASH_CONVERSION = .8
MIN_ADV20 = 12_000_000
STOCK_COUNT = 15
SECTOR_CAP = .25
HOLDING_SESSIONS = 252
FEATURE = 'reported_earnings_yield_pct'
MARKETS = ('TWSE','TPEX')


def number(v):
    if isinstance(v, bool):
        return None
    try:
        n = float(v)
        return n if math.isfinite(n) else None
    except (ValueError, TypeError):
        return None


def timestamp(s):
    t = dt.datetime.fromisoformat(s.replace('Z','+00:00'))
    if t.tzinfo is None:
        raise ValueError('LEAN_MISSING_TIMEZONE')
    return t


def year_quarter(period):
    if not re.fullmatch(r'\d{4}-Q[1-4]', period):
        raise ValueError('LEAN_BAD_QUARTER')
    return int(period[:4]), int(period[-1])


def ttm(latest, prior_fy, prior_same, field, quarter):
    vals = [number(s.get(field)) for s in (latest, prior_fy, prior_same)]
    if quarter == 4:
        return vals[0]
    return vals[0] + vals[1] - vals[2] if None not in vals else None


def facts(current, prev_fy, prev_same, ocf_current, ocf_fy, ocf_same, quote, industry, adv, quarter):
    """All financial fields are reported YTD; same-quarter comparison is aligned."""
    f = {k: ttm(current, prev_fy, prev_same, field, quarter) for k, field in (
        ('eps_ttm_indicative','basic_eps_ytd'),
        ('net_income_ttm_k','net_income_ytd_k'),
        ('operating_profit_ttm_k','operating_profit_ytd_k'))}
    f['ocf_ttm_k'] = ttm(ocf_current,ocf_fy,ocf_same,'operating_cashflow_ytd_k',quarter)
    def yoy(field):
        a,b = number(current.get(field)),number(prev_same.get(field))
        return (a / b - 1)*100 if a is not None and b is not None and b > 0 else None
    f['revenue_ytd_yoy_pct'] = yoy('revenue_ytd_k')
    f['operating_profit_ytd_yoy_pct'] = yoy('operating_profit_ytd_k')
    f['eps_ytd_yoy_pct'] = yoy('basic_eps_ytd')
    close = number(quote.get('close'))
    eps = f['eps_ttm_indicative']
    ocf, net = f['ocf_ttm_k'],f['net_income_ttm_k']
    f.update(reference_close=close,industry=industry,adv20_ntd=adv,
             pe_ttm_indicative=close/eps if close and close>0 and eps and eps>0 else None,
             ocf_to_net_income=ocf/net if ocf is not None and net is not None and net>0 else None)
    return f


def reasons(f, risk, quote):
    gaps=[]
    if not f['industry'] or '金融' in f['industry'] or '保險' in f['industry']:
        gaps.append('SECTOR_UNKNOWN_OR_FINANCIAL_SPECIAL_MODEL')
    if risk is None:
        gaps.append('CURRENT_RISK_LEDGER_MISSING')
        risk={}
    if risk.get('recommendation_blocked'):
        gaps.append('KNOWN_GOVERNANCE_BLOCK')
    if (risk.get('insider_sell_overlay') or {}).get('tier')=='HIGH_REVIEW':
        gaps.append('HIGH_INSIDER_SELL_REVIEW')
    flags = set(risk.get('warning_flags') or [])
    excluded = set(risk.get('exclusion_reasons') or [])
    if ('CB_LEGAL_CONVERSION_INPUTS_MISSING' in excluded or
        'POST_SNAPSHOT_CB_TERMS_UNVERIFIED' in flags or
        risk.get('equity_offering_overlay')):
        gaps.append('KNOWN_CAPITAL_STRUCTURE_REVIEW')
    if (risk.get('nonoperating_bridge') or {}).get('oneoff_original_adjustment'):
        gaps.append('KNOWN_NONRECURRING_EARNINGS_REVIEW')
    if f['pe_ttm_indicative'] is None:
        gaps.append('POSITIVE_REPORTED_EPS_OR_PRICE_MISSING')
    elif f['pe_ttm_indicative'] > MAX_PE:
        gaps.append('PE_ABOVE_15')
    if any(f[k] is None or f[k]<0 for k in ('revenue_ytd_yoy_pct','operating_profit_ytd_yoy_pct','eps_ytd_yoy_pct')):
        gaps.append('REVENUE_OPERATING_PROFIT_OR_EPS_NOT_NONDECLINING')
    if f['operating_profit_ttm_k'] is None or f['operating_profit_ttm_k']<=0:
        gaps.append('POSITIVE_OPERATING_PROFIT_MISSING')
    if f['ocf_to_net_income'] is None or f['ocf_to_net_income'] < MIN_CASH_CONVERSION:
        gaps.append('CASH_CONVERSION_BELOW_80PCT_OR_UNKNOWN')
    if f['adv20_ntd'] is None or f['adv20_ntd']<MIN_ADV20 or (number(quote.get('turnover_ntd')) or 0)<=0:
        gaps.append('LIQUIDITY_BELOW_12M_OR_INCOMPLETE')
    return gaps


def build(root, model, asof):
    """Use latest official archived rows only; never replay past signals with today's filings."""
    root=Path(root).resolve()
    refs={}
    cutoff=timestamp(asof)
    if timestamp(model['estimate_vintage'])>cutoff:
        raise ValueError('LEAN_FUTURE_RISK_LEDGER')
    def read(rel, expected=None):
        path=(root/rel).resolve()
        if root not in path.parents:
            raise ValueError('LEAN_UNSAFE_PATH')
        raw=path.read_bytes()
        h=hashlib.sha256(raw).hexdigest()
        if expected is not None and h!=expected:
            raise ValueError('LEAN_SOURCE_HASH_MISMATCH:'+str(rel))
        refs[path.relative_to(root).as_posix()]=h
        return json.loads(raw)
    def relative(p):
        return p.removeprefix('tw-market-data/')
    fm=read('fundamentals/latest_scan.json')
    period=fm['last_eligible_quarter']
    if model['financial_last_quarter']!=period:
        raise ValueError('LEAN_FINANCIAL_CONTEXT_MISMATCH')
    y,q=year_quarter(period)
    required=(period, f'{y-1}-Q4', f'{y-1}-Q{q}')
    def indexed(rows, market=None):
        out={}
        for row in rows:
            key=(row['market'],str(row['code']))
            if (market and key[0]!=market) or key in out:
                raise ValueError('LEAN_DUPLICATE_OR_WRONG_MARKET')
            out[key]=row
        return out
    statements={}
    for p in dict.fromkeys(required):
        for m in MARKETS:
            for kind in ('income','cashflow'):
                d=read(f'fundamentals/{p}/{m}_{kind}.json')
                if (d['period'],d['market'],d['kind'])!=(p,m,kind) or timestamp(d['capture_utc'])>cutoff:
                    raise ValueError('LEAN_STATEMENT_CONTEXT_MISMATCH')
                for row in d['rows']:
                    if (row.get('period')!=p or row.get('unit')!='NTD_thousands_except_EPS'
                        or row.get('year_to_date_values') is not True):
                        raise ValueError('LEAN_STATEMENT_UNIT_OR_PERIOD_MISMATCH')
                statements[(p,m,kind)]=indexed(d['rows'],m)
    pm=read('prices/latest_manifest.json')
    day=pm['date']
    if day!=model['asof_price_date'] or day>cutoff.astimezone(dt.timezone(dt.timedelta(hours=8))).date().isoformat():
        raise ValueError('LEAN_PRICE_CONTEXT_MISMATCH')
    latest=indexed(read(relative(pm['path']),pm['normalized_sha256']))
    if any(r['date']!=day for r in latest.values()):
        raise ValueError('LEAN_MIXED_CURRENT_PRICE_DATE')
    price_files=sorted(p for p in (root/'prices').glob('????-??-??.json') if p.stem<=day)[-20:]
    # 20 archived observations only; gaps or missing issuer bars never become zero.
    window_complete=(len(price_files)==20 and price_files[-1].stem==day and
          (dt.date.fromisoformat(day)-dt.date.fromisoformat(price_files[0].stem)).days<=35)
    volumes={}
    if window_complete:
        for p in price_files:
            rows=latest if p.stem==day else indexed(read(p.relative_to(root)))
            for key,r in rows.items():
                if r['date']!=p.stem:
                    raise ValueError('LEAN_MIXED_HISTORY_PRICE_DATE')
                v=number(r.get('turnover_ntd'))
                if v is not None and v>=0:
                    volumes.setdefault(key,[]).append(v)
    rm=read('latest_manifest.json')
    if timestamp(rm['capture_utc'])>cutoff or rm['period']!=model['revenue_month']:
        raise ValueError('LEAN_REVENUE_CONTEXT_MISMATCH')
    master=indexed([r for shard in rm['shards'] for r in read(relative(shard['path']),shard['sha256'])])
    risk=indexed(model.get('all_model_rows',model.get('all_model_row_summary',[])))
    result=[]
    for key,quote in sorted(latest.items()):
        market,code=key
        if market not in MARKETS:
            continue
        def get(kind,p):return statements[(p,market,kind)].get(key,{})
        adv=statistics.median(volumes[key]) if len(volumes.get(key,[]))==20 else None
        f=facts(*(get('income',p) for p in required),*(get('cashflow',p) for p in required),
                quote,master.get(key,{}).get('industry'),adv,q)
        r=risk.get(key)
        gaps=reasons(f,r,quote)
        feature=(100/f['pe_ttm_indicative']) if not gaps else None
        result.append(dict(code=code,market=market,industry=f['industry'],feature_available_at=asof,
            features={FEATURE:feature},adv20_ntd=adv,lean_facts=f,lean_exclusions=gaps,
            name=master.get(key,{}).get('name') or get('income',period).get('name') or quote.get('name'),
            recommendation_blocked=bool(r and r.get('recommendation_blocked')),
            features_are_research_not_quality_certification=True))
    meta=dict(status='CURRENT_RESEARCH_ONLY',price_date=day,financial_period=period,
        observed_price_sessions=len(price_files),observed_window_complete=window_complete,
        priced_issuers=len(result),eligible_issuers=sum(not r['lean_exclusions'] for r in result),
        exclusion_counts=dict(Counter(x for r in result for x in r['lean_exclusions'])),
        no_historical_pit_certification=True,eps_is_indicative_basic_eps_ytd_bridge_not_diluted_or_split_adjusted=True)
    return result,refs,meta


def review_list(rows):
    """Same fixed ranking and sector cap as the existing percentile portfolio selector."""
    eligible=sorted((r for r in rows if not r['lean_exclusions']),
                    key=lambda r:(-r['features'][FEATURE],r['market'],r['code']))
    counts=Counter();chosen=[]
    for r in eligible:
        if (counts[r['industry']]+1)/STOCK_COUNT>SECTOR_CAP+1e-12:
            continue
        chosen.append(r);counts[r['industry']]+=1
        if len(chosen)==STOCK_COUNT:break
    return chosen


if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser()
    p.add_argument('--data-root',default='tw-market-data')
    a=p.parse_args()
    root=Path(a.data_root)
    import gzip
    manifest=json.loads((root/'rankings/latest_research.json').read_bytes())
    receipt=manifest['full_results']
    packed=(root/'rankings/v880_full_results.json.gz').read_bytes()
    if hashlib.sha256(packed).hexdigest()!=receipt['sha256']:
        raise ValueError('LEAN_RISK_LEDGER_GZIP_HASH_MISMATCH')
    raw=gzip.decompress(packed)
    if hashlib.sha256(raw).hexdigest()!=receipt['json_sha256']:
        raise ValueError('LEAN_RISK_LEDGER_JSON_HASH_MISMATCH')
    model=json.loads(raw)
    now=dt.datetime.now(dt.timezone.utc).isoformat()
    rows,refs,meta=build(root,model,now)
    print(json.dumps(dict(meta=meta,full_risk_ledger_verified=True,
          top=review_list(rows),focus=[r for r in rows if r['code'] in ('2330','6257','6206','6605','9802','1615','2317','2881')]),ensure_ascii=False,indent=2))
