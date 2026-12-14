#!/usr/bin/env python3
"""Isolated before/after test of current-quarter bulk rollover; no publication."""
import argparse
import datetime as dt
import gzip
import hashlib
import json
import os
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

def stage_pr_income(root):
    """Use only the paired local quarter seed for the disposable PR smoke test."""
    if os.environ.get("GITHUB_EVENT_NAME")!="pull_request" or not os.environ.get("GITHUB_REF","").startswith("refs/pull/"):
        raise ValueError("PR_CHECKOUT_ONLY")
    expected=read(root/"fundamentals/latest_scan.json")["last_eligible_quarter"]
    evidence=root/"evidence/v880"
    snap=evidence/"snapshot.json.gz"
    manifest=evidence/"manifest.json"
    m=read(manifest)
    packed=snap.read_bytes()
    if sha(packed)!=m["gzip_sha256"] or sha(gzip.decompress(packed))!=m["json_sha256"]:
        raise ValueError("SNAPSHOT_HASH_MISMATCH")
    e=json.loads(gzip.decompress(packed))
    bulk=e["official_current_bulk"]
    allowed={"TWSE_income":"https://openapi.twse.com.tw/v1/opendata/t187ap06_L_ci",
             "TPEX_income":"https://mopsfin.twse.com.tw/opendata/t187ap06_O_ci.csv"}
    periods={bulk[k]["period"] for k in allowed}
    if periods=={expected}:
        return
    if len(periods)!=1 or next(iter(periods))>=expected:
        raise ValueError("INCONSISTENT_SOURCE_PERIOD")
    seed=read(root/"financial/latest_manifest.json")
    stamp=dt.datetime.fromisoformat(seed["captured_utc"])
    if stamp.tzinfo is None or stamp>dt.datetime.now(dt.timezone.utc):
        raise ValueError("FUTURE_OR_UNDATED_QUARTER_SEED")
    period=expected.replace("-","")
    selected=[s for s in seed["sources"] if s["kind"] in allowed]
    if len(selected)!=2 or {s["kind"] for s in selected}!=set(allowed):
        raise ValueError("PAIRED_INCOME_REQUIRED")
    for src in selected:
        k=src["kind"]
        path=Path("financial")/period/(k+".json")
        if src["url"]!=allowed[k] or src["period"]!=period or src["path"]!="tw-market-data/"+str(path):
            raise ValueError("UNEXPECTED_SOURCE_IDENTITY")
        raw=(root/path).read_bytes()
        if sha(raw)!=src["normalized_sha256"]:
            raise ValueError("SEED_HASH_MISMATCH")
        rows=json.loads(raw)
        codes=[str(x["公司代號"]).strip() for x in rows]
        if (len(rows)<500 or len(rows)!=src["issuer_rows"] or len(set(codes))!=len(rows)
                or "" in codes or any(f"{int(r['年度'])+1911}-Q{int(r['季別'])}"!=expected for r in rows)):
            raise ValueError("INVALID_QUARTER_SEED")
        bulk[k]=dict(period=expected,rows=rows,source=src["url"],sha256=src["sha256_original"],
                     normalized_sha256=sha(raw),fetched_at=stamp.isoformat(),unit="TWD_THOUSANDS_EXCEPT_EPS",
                     pr_smoke_test_only=True)
    raw=json.dumps(e,ensure_ascii=False,separators=(",",":")).encode()
    packed=gzip.compress(raw,mtime=0)
    m.update(gzip_sha256=sha(packed),json_sha256=sha(raw))
    snap.write_bytes(packed)
    manifest.write_text(json.dumps(m,ensure_ascii=False))
    print(json.dumps(dict(status="PR_OFFLINE_FIXTURE_ONLY",period=expected,captured_at=seed["captured_utc"],
                          hashes={k:bulk[k]["normalized_sha256"] for k in allowed},production_publish=False)))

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
    p.add_argument("--out",type=Path)
    p.add_argument("--stage-pr-income",action="store_true")
    p.add_argument("--disposable-checkout",action="store_true",required=True)
    a=p.parse_args()
    if a.stage_pr_income:
        stage_pr_income(a.data_root)
    elif a.out is not None:
        run(a.data_root,a.out)
    else:
        p.error("--out is required for comparison")
