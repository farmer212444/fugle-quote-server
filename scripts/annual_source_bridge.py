"""Bounded public filing index and dated exchange observations for annual review."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import datetime as dt
import hashlib
import gzip
import json
import time
import urllib.request
import urllib.parse
import re
import sys
import http.client

from scripts.annual_backfill import TW, OTC, check
from scripts.annual_validation_review import HISTORY
from scripts.v893_tpex_daily_backfill import daily_url

OUT=Path("annual-inputs")
INDEX="https://doc.twse.com.tw/server-java/t57sb01"
CODES=("2330","2317","9802","2376","6206")


def requests_for(source, calendar):
    if source=="index":
        for year in range(2022,2026):
            for code in CODES:
                yield f"{year}_{code}", INDEX+f"?co_id={code}&colorchg=1&mtype=A&step=1&year={year-1911}"
        return
    for year in HISTORY:
        if source=="industry":
            for route in ("sii","otc"):
                yield f"{year}_{route}",f"https://mopsov.twse.com.tw/nas/t21/{route}/t21sc03_{year-1912}_11_0.html"
            continue
        for d in [*calendar[f"{year}-01"]["days"][:2],calendar[f"{year}-12"]["days"][-1]]:
            yield d,(daily_url(d) if source=="TPEX" else TW+"afterTrading/MI_INDEX?response=json&type=ALLBUT0999&date="+d.replace("-",""))
        yield str(year),(TW+f"exRight/TWT49U?response=json&startDate={year}0101&endDate={year}1231"
                         if source=="TWSE" else OTC+f"bulletin/exDailyQ?response=json&startDate={year}/01/01&endDate={year}/12/31")


def validate(source,key,raw):
    if not 300<len(raw)<=6000000:
        raise ValueError("SIZE")
    if source=="index":
        year,code=key.split("_")
        names=re.findall(fr'{year}0[1-4]_{code}_A[A-Za-z0-9_]+\.pdf'.encode(),raw,re.I)
        if not names:
            raise ValueError("NO_MATCHING_FILING")
        return sorted(set(n.decode() for n in names))
    if source=="industry":
        return check("revenue",str(int(key[:4])-1)+"-11",raw)
    return check(("events_" if len(key)==4 else "price_")+source,key,raw)


def warmup(source,calendar):
    for year in HISTORY:
        days=calendar[f"{year-1}-12"]["days"][-19:]
        if len(days)!=19 or sorted(set(days))!=days:
            raise ValueError("WARMUP_DATES")
        for d in days:
            yield d,(daily_url(d) if source=="TPEX" else TW+"afterTrading/MI_INDEX?response=json&type=ALLBUT0999&date="+d.replace("-",""))


def collect(source):
    calendar=json.loads(Path("research/annual_session_candidates.json").read_text())
    report={}
    plan=warmup if "--warmup" in sys.argv else requests_for
    for key,url in plan(source,calendar):
        record=report[key]={"url":url}
        dest=OUT/(source+"_"+key+".gz")
        for attempt in range(2):
            try:
                time.sleep(1.5+attempt*2)
                req=urllib.request.Request(url,headers={"User-Agent":"Mozilla/5.0 (annual financial research)"})
                with urllib.request.urlopen(req,timeout=45) as resp:
                    if urllib.parse.urlsplit(resp.url).hostname!=urllib.parse.urlsplit(url).hostname:
                        raise ValueError("UNEXPECTED_HOST")
                    raw=resp.read(6000001)
                summary=validate(source,key,raw)
                dest.write_bytes(gzip.compress(raw,mtime=0))
                record.update(summary=summary,sha256=hashlib.sha256(raw).hexdigest(),
                              observed=dt.datetime.now(dt.timezone.utc).isoformat())
                record.pop("error",None)
                break
            except (ValueError,http.client.HTTPException,OSError,KeyError,IndexError,TypeError) as exc:
                record["error"]=str(exc)[:130]
                if isinstance(exc,ValueError):
                    break
        (OUT/(source+".json")).write_text(json.dumps(report,indent=2))
    print(source,len(report),[k for k,r in report.items() if "error" in r])


if __name__=="__main__":
    OUT.mkdir(exist_ok=True)
    with ThreadPoolExecutor(max_workers=4) as pool:
        sources=("TWSE","TPEX") if "--warmup" in sys.argv else ("index","TWSE","TPEX","industry")
        list(pool.map(collect,sources))
