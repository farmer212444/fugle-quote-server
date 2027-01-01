"""Research archive. Captures are not point-in-time admissions or signals."""
import datetime as dt
import gzip
import http.client
from itertools import zip_longest
import hashlib
import json
from pathlib import Path
import re
from concurrent.futures import ThreadPoolExecutor
import sys
import time

from scripts.annual_validation_review import HISTORY
from scripts.insider_marketwide import fetch, parse_detail, parse_irb110, MOPS_URL, MARKETS, IRB_HOST
from scripts.v893_tpex_daily_backfill import daily_url, parse_daily

ROOT=Path('annual-cache')
TW='https://www.twse.com.tw/rwd/zh/'
OTC='https://www.tpex.org.tw/www/zh-tw/'


# TWSE 0050 was suspended for its 4:1 split, not the rest of the market.
# https://www.twse.com.tw/staticFiles/news/news/tsecnews/8a8216d696b406fc0196ce27c2e90063.pdf
ETF_SUSPENSION = {"2025-06-"+d for d in ("11","12","13","16","17")}


def calendar(data):
    months=[f'{y}-{m:02d}' for y in HISTORY for m in range(1,13)]
    if not set(months).issubset(data):
        raise ValueError('MISSING_MONTH')
    days=[]
    for m in months:
        seq=data[m]['days']
        if not seq or sorted(set(seq))!=seq or any(dt.date.fromisoformat(d).isoformat()[:7]!=m for d in seq):
            raise ValueError('INVALID_SESSION_LIST')
        days.extend(seq)
    return months,sorted(set(days) | {d for d in ETF_SUSPENSION if d[:7] in months})


def check(kind, date, raw):
    if kind=='insider':
        d=parse_detail(raw)
        return {k:d[k] for k in ('buy_shares','sell_shares')}
    if kind.startswith('master'):
        return {'issuers':len(parse_irb110(raw))}
    if kind.startswith('revenue'):
        body=raw.decode('utf-8' if re.search(b'utf-8',raw[:1000],re.I) else 'cp950',errors='replace')
        txt=re.sub(r'\s+','',''.join(re.split('<[^>]+>',body)))
        y,m=map(int,date.split('-'))
        if ('當月營收' not in txt or not re.search(fr'{y-1911}年0?{m}月',txt)
                or len(re.findall('<tr',body,re.I))<300):
            raise ValueError('REVENUE_PERIOD_OR_TABLE')
        return {'raw_table_only':True}
    if kind=='price_TPEX':
        return {'codes':len(parse_daily(raw,date))}
    doc=json.loads(raw.decode('utf-8-sig'))
    if str(doc.get('stat','')).upper()!='OK':
        raise ValueError('NO_VERIFIED_TABLE')
    if kind=='price_TWSE':
        if doc.get('date')!=date.replace('-',''):
            raise ValueError('WRONG_DAY')
        for t in doc.get('tables',[]):
            if {'證券代號','開盤價','收盤價','成交金額'}<=set(t.get('fields',[])):
                codes={r[0] for r in t['data'] if re.fullmatch(r'[0-9]{4}',r[0])}
                if len(codes)>=500 and ('0050' in codes or date in ETF_SUSPENSION):
                    return {'codes':len(codes)}
        raise ValueError('INCOMPLETE_QUOTES')
    tables=doc.get('tables') or [doc]
    for table in tables:
        rows=table.get('data',[])
        if not rows or not any('息' in str(f) or '權' in str(f) for f in table.get('fields',[])):
            continue
        if all(re.match(fr'^(?:{date}|{int(date)-1911})[/年-]',str(row[0]).strip()) for row in rows):
            return {'event_rows':len(rows),'adjustment_verified':False}
    raise ValueError('EVENT_YEAR_OR_FORMAT')


def interleave(seq):
    groups=[[x for x in seq if x.startswith(str(y))] for y in HISTORY]
    return [x for row in zip_longest(*groups) for x in row if x]


def sources(months,days):
    months,days=interleave(months),interleave(days)
    for market,route in MARKETS.items():
        for m in months:
            year,month=map(int,m.split('-'))
            yield 'master_'+market,m,f'{IRB_HOST}/publish/{route}/{year-1911}IRB110_{month:02d}.HTM',None
            yield 'revenue_'+market,m,f'https://mopsov.twse.com.tw/nas/t21/{route}/t21sc03_{year-1911}_{month}_0.html',None
    for year in HISTORY:
        yield 'events_TWSE',str(year),TW+f'exRight/TWT49U?response=json&startDate={year}0101&endDate={year}1231',None
        yield 'events_TPEX',str(year),OTC+f'bulletin/exDailyQ?response=json&startDate={year}/01/01&endDate={year}/12/31',None
    for d in days:
        yield 'price_TWSE',d,TW+'afterTrading/MI_INDEX?response=json&type=ALLBUT0999&date='+d.replace('-',''),None
        yield 'price_TPEX',d,daily_url(d),None


def holders(months,probe=False):
    # Membership is taken from that month, never the 2026 universe.
    for m in interleave(months):
        codes=set()
        for market in MARKETS:
            path=ROOT/('master_'+market)/(m+'.gz')
            if not path.exists():
                continue
            try:
                codes.update(parse_irb110(read(path,m)))
            except (OSError,ValueError,EOFError,KeyError):
                continue
        for code in sorted(codes)[:1 if probe else None]:
            yield 'insider',m+'_'+code,MOPS_URL,dict(companyId=code,dataType='2',
                subsidiaryCompanyId='',year=str(int(m[:4])-1911),month=m[-2:])


def read(path,key):
    r=json.loads(path.with_suffix('.json').read_text())
    raw=gzip.decompress(path.read_bytes())
    if r['key']!=key or hashlib.sha256(raw).hexdigest()!=r['sha256']:
        raise ValueError('CACHE_CORRUPT')
    return raw


def collect(items,limits,deadline):
    result={}
    for kind,key,url,payload in items:
        s=result.setdefault(kind,dict(requests=0,observed=0,planned=0,errors=[],streak=0,by_year={str(y):0 for y in HISTORY}))
        s['planned']+=1
        path=ROOT/kind/(key+'.gz')
        try:
            if path.exists():
                check(kind,key,read(path,key))
            else:
                if time.monotonic()>deadline or s['requests']>=limits or s['streak']>=(5 if kind=='events_TPEX' else 2):
                    continue
                s['requests']+=1
                time.sleep(1.5)
                raw=fetch(url,payload,timeout=60 if kind=='events_TPEX' else 16)
                if len(raw)>6000000:
                    raise ValueError('OVERSIZE')
                summary=check(kind,key,raw)
                rec=dict(key=key,url=url,payload=payload,summary=summary,
                         captured_at=dt.datetime.now(dt.timezone.utc).isoformat(),
                         sha256=hashlib.sha256(raw).hexdigest())
                path.parent.mkdir(parents=True,exist_ok=True)
                path.with_suffix('.json').write_text(json.dumps(rec))
                path.write_bytes(gzip.compress(raw,mtime=0))
            s['observed']+=1
            s['by_year'][key[:4]]+=1
            s['streak']=0
        except (http.client.HTTPException,AttributeError,OSError,EOFError,ValueError,KeyError,TypeError,IndexError) as e:
            s['streak']+=1
            if len(s['errors'])<3:
                s['errors'].append([key,str(e)[:80]])
    return result


if __name__=='__main__':
    months,days=calendar(json.loads(Path('research/annual_session_candidates.json').read_text()))
    small='--probe' in sys.argv
    start=time.monotonic()
    # Limit each provider to one request at a time, with independent time budgets.
    batches={}
    for item in sources(months,days):
        batches.setdefault(item[2].split('/')[2],[]).append(item)
    report={}
    with ThreadPoolExecutor(max_workers=4) as pool:
        tasks=[pool.submit(collect,items,5 if small else 60,start+(205 if small else 670))
               for items in batches.values()]
        for task in tasks:
            report.update(task.result())
    report.update(collect(holders(months,small),5 if small else 60,start+(295 if small else 960)))
    data=dict(years=HISTORY,counts=report,insider_denominator='only_available_monthly_masters',
              social_coverage={'PTT':'PENDING_COMPLETE_ARCHIVE','Dcard':'PENDING_COMPLETE_ARCHIVE'},
              formal_Aplus_created=0,verified_returns=None,calendar_verified=False,
              publication_vintages_verified=False,corporate_actions_complete=False)
    Path('annual-coverage.json').write_text(json.dumps(data,ensure_ascii=False,indent=2))
    print(json.dumps(data,ensure_ascii=False))
