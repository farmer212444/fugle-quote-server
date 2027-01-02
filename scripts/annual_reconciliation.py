"""Historical cross-check only. Never backdate a present-day financial archive."""
import json
import re
import gzip
import hashlib
import math
from collections import Counter
import statistics
from pathlib import Path
from scripts.annual_source_bridge import validate
from scripts.annual_validation_review import HISTORY
from scripts.five_year_sources import dependencies
from scripts.tw_fundamentals import load
from scripts.lean_value_inputs import facts, reasons, review_list, FEATURE, STOCK_COUNT
from scripts.v893_tpex_daily_backfill import parse_daily

ROOT=Path("tw-market-data")


def original(folder,source,key):
    meta=json.loads((folder/(source+".json")).read_text())[key]
    raw=gzip.decompress((folder/(source+"_"+key+".gz")).read_bytes())
    if hashlib.sha256(raw).hexdigest()!=meta.get("sha256"):
        raise ValueError("INVALID_HASH "+key)
    validate(source,key,raw)
    return raw


def positive(x):
    try:
        n=float(str(x).strip().replace(",",""))
        return n if math.isfinite(n) and n>0 else None
    except ValueError:
        return None


def quotes(folder,source,date):
    raw=original(folder,source,date)
    if source=="TPEX":
        return parse_daily(raw,date)
    for t in json.loads(raw.decode("utf-8-sig"))["tables"]:
        fields=t.get("fields",[])
        if {"證券代號","開盤價","收盤價","成交金額"}<=set(fields):
            out={}
            for row in t["data"]:
                code=row[fields.index("證券代號")].strip()
                if not re.fullmatch("[0-9]{4}",code):
                    continue
                if code in out:
                    raise ValueError("DUPLICATE "+code)
                out[code]={name:positive(row[fields.index(col)]) for name,col in
                           (("open","開盤價"),("close","收盤價"),("turnover_ntd","成交金額"))}
            return out
    raise ValueError("NO_TWSE_QUOTES")


def annual_tables(year,market):
    tables=[]
    for kind in ("income","cashflow"):
        for period in dependencies(year):
            path=ROOT/"fundamentals"/period/f"{market}_{kind}.json"
            doc=load(path,period,market,kind)
            if not doc:
                raise ValueError("BAD_STATEMENT "+str(path))
            tables.append({r["code"]:r for r in doc["rows"]})
    return tables


def diagnostic_pool(year,market,industries,history):
    if len(history)!=20:
        raise ValueError("NEED_20_DAYS")
    tables=annual_tables(year,market)
    output=[]
    for code in sorted(set.intersection(*(set(t) for t in tables))):
        series=[day.get(code,{}) for day in history]
        values=[r.get("turnover_ntd") for r in series]
        if not all(positive(v) for v in values):
            continue
        sector=industries.get(code)
        f=facts(*(t[code] for t in tables),series[-1],sector,statistics.median(values),3)
        gaps=reasons(f,None,series[-1])
        # Keep the missing risk check explicit. This pool only sizes document review.
        if gaps!=["CURRENT_RISK_LEDGER_MISSING"]:
            continue
        output.append(dict(market=market,code=code,name=tables[0][code]["name"],industry=sector,
                           features={FEATURE:100/f["pe_ttm_indicative"]},lean_exclusions=[],
                           unverified=["risk_ledger","publication_vintage","corporate_actions"]))
    return output


def html_rows(raw):
    from lxml import html
    encoding="utf8" if b"utf-8" in raw[:2000].lower() else "cp950"
    root=html.fromstring(raw.decode(encoding,errors="replace"))
    for row in root.xpath("//tr"):
        if row.xpath(".//table"):
            continue
        yield [x.text_content().strip() for x in row.xpath("./td|./th")]


def industries(folder,year,market):
    route="sii" if market=="TWSE" else "otc"
    raw=original(folder,"industry",f"{year}_{route}")
    sector=None
    mapping={}
    for cells in html_rows(raw):
        if not cells:
            continue
        if cells[0].startswith("產業別："):
            sector=cells[0].split("：",1)[1].strip()
        if re.fullmatch("[0-9]{4}",cells[0]):
            if not sector or cells[0] in mapping:
                raise ValueError("SECTOR_MISSING_OR_DUPLICATE")
            mapping[cells[0]]=sector
    if len(mapping)<300:
        raise ValueError("TRUNCATED_INDUSTRY_TABLE")
    return mapping


def filing(raw,code,period,cutoff):
    import datetime as dt
    year,q=period.split("-Q")
    candidates=[r for r in html_rows(raw) if len(r)==11 and r[0]==code and
                r[7]==f"{year}0{q}_{code}_AI1.pdf" and r[5]=="IFRSs合併財報"]
    if len(candidates)!=1:
        return dict(status="ABSENT_OR_AMBIGUOUS")
    r=candidates[0]
    roc,rest=r[9].split("/",1)
    date=dt.datetime.strptime(str(int(roc)+1911)+"/"+rest,"%Y/%m/%d %H:%M:%S").isoformat()+"+08:00"
    status="INDEX_ONLY" if r[10]=="無" else "CHECK_CORRECTION"
    if date[:10]>=cutoff:
        status="LATE_OR_SAME_DAY"
    return dict(status=status,uploaded=date,correction=r[10],name=r[7],size=r[8])


def filing_review(folder,year,code):
    out={}
    for p in dependencies(year):
        key=p[:4]+"_"+code
        try:
            raw=original(folder,"index",key)
            out[p]=filing(raw,code,p,f"{year}-01-01")
        except (ValueError,KeyError,OSError):
            out[p]=dict(status="UNAVAILABLE")
    return out


def dividends(core,market,year,entry,exit_day):
    doc=json.loads(original(core,market,str(year)).decode("utf-8-sig"))
    tables=doc.get("tables") or [doc]
    match=[t for t in tables if "權/息" in t.get("fields",[])]
    if len(match)!=1:
        raise ValueError("EVENT_TABLE")
    table=match[0]
    payouts={}
    for row in table["data"]:
        roc,m,d=map(int,re.findall(r"\d+",row[0]))
        date=f"{roc+1911 if roc<1911 else roc:04}-{m:02}-{d:02}"
        if not entry<date<=exit_day:
            continue
        code=row[1].strip()
        fields=table["fields"]
        kind=row[fields.index("權/息")].strip()
        value=positive(row[fields.index("現金股利" if market=="TPEX" else "權值+息值")])
        if kind not in ("息","除息") or value is None or payouts.get(code,0) is None:
            payouts[code]=None
        else:
            payouts[code]=payouts.get(code,0)+value
    return payouts


def endpoint(row,entry,exit_bar,payouts,policy):
    # Only sensitivity to quoted endpoints. Do not assume a missing action means verified zero.
    code=row["code"]
    dividend=payouts.get(code,0)
    if dividend is None:
        return {"status":"RIGHTS_OR_COMPLEX_EVENT"}
    op,cl=positive(entry.get("open")),positive(exit_bar.get("close"))
    tin,tout=positive(entry.get("turnover_ntd")),positive(exit_bar.get("turnover_ntd"))
    if not all((op,cl,tin,tout)):
        return {"status":"QUOTE_MISSING"}
    cash=policy["reference_capital_ntd"]/STOCK_COUNT
    c=policy["costs"]["stock"]
    paid=cash+max(cash*c["buy_fee_rate"],c["minimum_fee_ntd"])
    units=cash/(op*(1+c["buy_slippage_rate"]+c["half_spread_rate"]))
    capacity=policy["max_daily_participation"]*min(tin,tout*cash/(units*cl))*STOCK_COUNT
    if cash*STOCK_COUNT>capacity:
        return dict(status="CAPACITY",portfolio_cap_ntd=capacity)
    proceeds=units*cl*(1-c["sell_slippage_rate"]-c["half_spread_rate"])
    net=proceeds*(1-c["sell_tax_rate"])-max(proceeds*c["sell_fee_rate"],c["minimum_fee_ntd"])+units*dividend
    return dict(status="ENDPOINT_ONLY",portfolio_cap_ntd=capacity,open=op,close=cl,cash_seen=dividend,change=net/paid-1)


def run(core,warm):
    from scripts.annual_source_bridge import CODES
    calendar=json.loads(Path("research/annual_session_candidates.json").read_text())
    policy=json.loads((ROOT/"config/return_model_search_lean_v2.json").read_text())
    result=dict(model_returns=None,formal_Aplus_created=0,years={})
    for year in HISTORY:
        line=result["years"][year]=dict(index={c:filing_review(core,year,c) for c in CODES},
                                       missing=[],markets={},document_queue=[])
        signal,entry=calendar[f"{year}-01"]["days"][:2]
        end=calendar[f"{year}-12"]["days"][-1]
        preceding=calendar[f"{year-1}-12"]["days"][-19:]
        pool=[]
        endpoints={}
        for m in ("TWSE","TPEX"):
            dates={}
            for d in preceding+[signal,entry,end]:
                try:
                    dates[d]=quotes(warm if d in preceding else core,m,d)
                except (OSError,KeyError,ValueError):
                    line["missing"].append([m,d])
            if len(dates)!=22:
                continue
            candidates=diagnostic_pool(year,m,industries(core,year,m),[dates[d] for d in preceding+[signal]])
            line["markets"][m]=len(candidates)
            pool.extend(candidates)
            endpoints[m]=(dates[entry],dates[end],dividends(core,m,year,entry,end))
        if line["missing"]:
            continue
        for r in review_list(pool):
            a,b,events=endpoints[r["market"]]
            r.pop("lean_exclusions")
            r["endpoint"]=endpoint(r,a.get(r["code"],{}),b.get(r["code"],{}),events,policy)
            line["document_queue"].append(r)
        line["status_counts"]=dict(Counter(x["endpoint"]["status"] for x in line["document_queue"]))
        line["queue_only"]=True
    return result


if __name__=="__main__":
    import sys
    print(json.dumps(run(Path(sys.argv[1]),Path(sys.argv[2])),ensure_ascii=False,indent=2))
