"""Inspect ambiguous listings and links in the 5-issuer review only."""
from scripts.annual_source_bridge import INDEX,OUT
from scripts.insider_marketwide import fetch
import hashlib
import gzip
import json
import time

def targets():
    for code,period in (("2317","202403"),("2376","202204")):
        yield code+"-"+period,("https://mopsov.twse.com.tw/mops/web/t56sb31_q1?step=2&colorchg=1"
                             f"&TYPEK=sii&kind=&CID={code}&YEAR_SEASON={period}&RID=4&DTYPE=I1&SKEY=1&firstin=1")
    for code in ("9802","2376"):
        yield code+"-2024",INDEX+f"?step=1&colorchg=1&co_id={code}&year=113&mtype=A"


if __name__=="__main__":
    OUT.mkdir(exist_ok=True)
    report={}
    for key,url in targets():
        time.sleep(2)
        rec=report[key]={"url":url,"verified":False}
        try:
            raw=fetch(url,timeout=30)
            if not 50<len(raw)<2000000:
                raise ValueError("SIZE")
            rec.update(sha256=hashlib.sha256(raw).hexdigest())
            (OUT/(key+".gz")).write_bytes(gzip.compress(raw,mtime=0))
        except (ValueError,OSError) as exc:
            rec["error"]=str(exc)[:120]
    (OUT/"resolution.json").write_text(json.dumps(report,indent=2))
