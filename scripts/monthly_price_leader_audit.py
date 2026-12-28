#!/usr/bin/env python3
"""Read-only monthly price-leader diagnostic; not a trading or A+ backtest."""
import argparse
import datetime as dt
import hashlib
import json
import math
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from scripts.v8a8_forward_top30_0050 import CONFIG, OUT, verify_locked, aware, TAIPEI

def read(path):
    return json.loads(path.read_bytes())

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def freshness(research, manifest):
    used = dt.date.fromisoformat(research["asof_price_date"])
    latest = dt.date.fromisoformat(manifest["date"])
    if used > latest:
        raise ValueError("RESEARCH_PRICE_AFTER_MANIFEST")
    return dict(research_price_date=str(used), latest_archived_price_date=str(latest),
                calendar_day_gap=(latest-used).days,
                current_vs_archived_prices=used == latest,
                current_ranking_allowed=used == latest,
                exchange_latest_session_independently_verified=False)

def key(row):
    market, code = row.get("market"), row.get("code")
    if market not in ("TWSE", "TPEX") or not isinstance(code, str):
        raise ValueError("INVALID_SECURITY_IDENTITY")
    return market, code

def price_map(rows, day):
    if not isinstance(rows, list) or not rows:
        raise ValueError("EMPTY_PRICE_FILE")
    result, seen = {}, set()
    for row in rows:
        k = key(row)
        if k in seen or row.get("date") != day:
            raise ValueError("DUPLICATE_OR_WRONG_DATE_PRICE")
        seen.add(k)
        if not re.fullmatch(r"[1-9][0-9]{3}", k[1]):
            continue
        close = row.get("close")
        if close is None:
            continue
        if type(close) not in (int, float) or not math.isfinite(close) or close <= 0:
            raise ValueError("INVALID_CLOSE")
        result[k] = (close, row.get("name"))
    return result

def compare(start_rows, end_rows, start, end, selection, k=100):
    a, b = price_map(start_rows, start), price_map(end_rows, end)
    if not 0 < k <= len(a.keys() & b.keys()):
        raise ValueError("INSUFFICIENT_COMPARABLE_UNIVERSE")
    common = a.keys() & b.keys()
    ordered = sorted(common, key=lambda x: (-(b[x][0]/a[x][0]-1), x))
    ranks = {x: i for i,x in enumerate(ordered, 1)}
    picks = selection["research_top30"]
    chosen = [key(row) for row in picks]
    if not chosen or len(set(chosen)) != len(chosen):
        raise ValueError("EMPTY_OR_DUPLICATE_SELECTION")
    # Strict prior cutoff: do not allow a cohort formed after the starting close.
    cutoff = dt.datetime.combine(dt.date.fromisoformat(start), dt.time(13,30), TAIPEI)
    if max(aware(selection[f]) for f in ("selection_committed_at_utc",
                                          "archive_eligible_signal_at")) > cutoff:
        raise ValueError("SELECTION_AFTER_START_CLOSE")
    if dt.date.fromisoformat(end) <= dt.date.fromisoformat(start):
        raise ValueError("INVALID_WINDOW")
    def record(x):
        return dict(market=x[0], code=x[1], name=b[x][1] or a[x][1],
                    market_rank=ranks[x], price_change_pct=100*(b[x][0]/a[x][0]-1))
    leaders = [record(x) for x in ordered[:k]]
    hits = [record(x) for x in chosen if x in ranks and ranks[x] <= k]
    observed = sum(x in ranks for x in chosen)
    return dict(status="OBSERVED_UNADJUSTED_PRICE_DIAGNOSTIC",
                universe_count=len(common), start_only_count=len(a.keys()-b.keys()),
                end_only_count=len(b.keys()-a.keys()), selection_count=len(chosen),
                comparable_selection_count=observed, missing_selection_count=len(chosen)-observed,
                observed_hits=len(hits), observed_leader_coverage_pct=100*len(hits)/k,
                precision_pct=100*len(hits)/len(chosen) if observed==len(chosen) else None,
                random_expected_hits_comparable=observed*k/len(common),
                leaders=leaders, hits=hits,
                selected=[dict(market=x[0],code=x[1],market_rank=ranks.get(x),
                               price_change_pct=record(x)["price_change_pct"] if x in ranks else None)
                          for x in chosen])

def audit(root, start, end, cohort):
    root = Path(root)
    start_date, end_date = dt.date.fromisoformat(start), dt.date.fromisoformat(end)
    if end_date <= start_date:
        raise ValueError("INVALID_WINDOW")
    if not re.fullmatch(r"20[0-9]{2}-(0[1-9]|1[0-2])", cohort):
        raise ValueError("INVALID_COHORT_MONTH")
    files = dict(start=root/"prices"/(start+".json"),
                 end=root/"prices"/(end+".json"),
                 selection=root/OUT/"monthly"/(cohort+".json"),
                 policy=root/CONFIG)
    state = freshness(read(root/"rankings/latest_research.json"),
                      read(root/"prices/latest_manifest.json"))
    report = dict(schema="MONTHLY_PRICE_LEADER_DIAGNOSTIC_V1", start=start, end=end,
                  cohort_month=cohort, freshness=state,
                  formal_performance_verified=False, formal_Aplus_changed=False,
                  limitations=["Unadjusted closes; no dividends, splits, fills or costs",
                               "Matched four-digit listed/OTC identities only; not verified PIT common-stock universe",
                               "Ties broken deterministically by market and code",
                               "Cohort may be carried forward; not a new monthly forecast",
                               "Source hashes and lock checked; independent original replay not performed"])
    missing = [name for name,path in files.items() if not path.is_file()]
    if missing:
        return dict(report,status="BLOCKED_MISSING_INPUTS",missing=missing,observed_hits=None)
    selection = verify_locked(read(files["selection"]), read(files["policy"]))
    if selection.get("month") != cohort:
        raise ValueError("SELECTION_MONTH_MISMATCH")
    receipt = root/selection["frozen_source_receipt"]
    if not receipt.resolve().is_relative_to(root.resolve()) or not receipt.is_file():
        raise ValueError("MISSING_OR_UNSAFE_FROZEN_RECEIPT")
    if sha(receipt) != selection["frozen_source_receipt_sha256"]:
        raise ValueError("FROZEN_RECEIPT_HASH_MISMATCH")
    result = compare(read(files["start"]),read(files["end"]),start,end,selection)
    return dict(report,**result,source_sha256={name:sha(path) for name,path in files.items()})

if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--data-root",default="tw-market-data")
    p.add_argument("--start",required=True,help="Explicit prior month-end session")
    p.add_argument("--end",required=True,help="Explicit month-end session")
    p.add_argument("--cohort",required=True,help="Existing frozen YYYY-MM cohort")
    args = p.parse_args()
    print(json.dumps(audit(args.data_root,args.start,args.end,args.cohort),
                     ensure_ascii=False,indent=2,allow_nan=False))
