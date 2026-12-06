#!/usr/bin/env python3
"""Isolated before/after test of current-quarter bulk rollover; no publication."""
import argparse
import datetime as dt
import gzip
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from build_v880_evidence import fetch

def sha(b):
    return hashlib.sha256(b).hexdigest()

def read(p):
    return json.loads(p.read_bytes())

def summarize(path):
    doc=read(path)
    return dict(price_date=doc["asof_price_date"],period=doc["financial_last_quarter"],
                scope=doc["data_scope"],status_counts=doc["universe_status_counts"],
                formal_Aplus_unchanged_by_probe_policy=True)

def run(root,out):
    root=root.resolve()
    out=out.resolve()
    out.mkdir(parents=True,exist_ok=True)
    evidence=root/"evidence/v880"
    snap=evidence/"snapshot.json.gz"
    manifest=evidence/"manifest.json"
    original=snap.read_bytes()
    original_manifest=manifest.read_bytes()
    m=json.loads(original_manifest)
    if sha(original)!=m["gzip_sha256"]:
        raise ValueError("SNAPSHOT_HASH_MISMATCH")
    raw=gzip.decompress(original)
    if sha(raw)!=m["json_sha256"]:
        raise ValueError("SNAPSHOT_JSON_HASH_MISMATCH")
    e=json.loads(raw)
    expected=read(root/"fundamentals/latest_scan.json")["last_eligible_quarter"]
    kinds={"TWSE_income","TPEX_income"}
    allowed={"TWSE_income":"https://openapi.twse.com.tw/v1/opendata/t187ap06_L_ci",
             "TPEX_income":"https://mopsfin.twse.com.tw/opendata/t187ap06_O_ci.csv"}
    sources=[s for s in read(root/"financial/latest_manifest.json")["sources"] if s["kind"] in kinds]
    if len(sources)!=2 or {s["kind"] for s in sources}!=kinds:
        raise ValueError("MISSING_CURRENT_INCOME_SOURCE")
    report=dict(schema="BULK_ROLLOVER_PROBE_V1",expected_period=expected,
                archived_periods={k:v["period"] for k,v in e["official_current_bulk"].items()},
                formal_certification=False,production_publish=False)
    def valuation(label):
        dest=out/label
        subprocess.run([sys.executable,str(Path(__file__).with_name("tw_v880_run.py")),
                        "--data-dir",str(root),"--out-dir",str(dest),
                        "--target-date","2027-12-31"],check=True)
        return summarize(dest/"latest_research.json")
    try:
        report["before"]=valuation("before")
        fresh={}
        for source in sources:
            k=source["kind"]
            if source["url"]!=allowed[k] or source["period"]!=expected.replace("-",""):
                raise ValueError("UNEXPECTED_SOURCE_IDENTITY")
            _,raw,obj=fetch(source)
            if obj["period"]!=expected or obj["sha256"]!=sha(raw):
                raise ValueError("CURRENT_INCOME_PERIOD_OR_HASH_MISMATCH")
            codes=[str(x["公司代號"]) for x in obj["rows"]]
            if len(set(codes))!=len(codes):
                raise ValueError("DUPLICATE_OFFICIAL_ISSUER")
            (out/(k+".original")).write_bytes(raw)
            fresh[k]=obj
        report["new_sources"]={k:{n:v[n] for n in ("period","source","sha256","fetched_at")} for k,v in fresh.items()}
        e["official_current_bulk"].update(fresh)
        raw=json.dumps(e,ensure_ascii=False,separators=(",",":")).encode()
        packed=gzip.compress(raw,mtime=0)
        m.update(gzip_sha256=sha(packed),json_sha256=sha(raw))
        snap.write_bytes(packed)
        manifest.write_text(json.dumps(m,ensure_ascii=False))
        report["after"]=valuation("after")
        report["status"]="COMPARISON_COMPLETE_NOT_CERTIFIED"
    except Exception as exc:
        report["status"]="PROBE_FAILED"
        report["error"]=str(exc)
        raise
    finally:
        snap.write_bytes(original)
        manifest.write_bytes(original_manifest)
        (out/"comparison.json").write_text(json.dumps(report,ensure_ascii=False,indent=2))
        print(json.dumps(report,ensure_ascii=False))
    return report

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--data-root",default="tw-market-data",type=Path)
    p.add_argument("--out",required=True,type=Path)
    p.add_argument("--disposable-checkout",action="store_true",required=True)
    a=p.parse_args()
    run(a.data_root,a.out)
