#!/usr/bin/env python3
"""Research-only archived selection mark-to-market diagnostics; not a backtest.
Run on pinned source checkout: python scripts/meta_alpha_frozen_price_diagnostic.py --root /path/to/checkout
No execution, factor fitting, network fetch, or A+ certification.
"""
import argparse
import hashlib
import json
import math
import statistics
from datetime import datetime
from pathlib import Path

SOURCE = "d85755df6a37e0e5025af9e2ecbc892b97c6aa2e"
FILES = {
    "selection": ("experiments/forward_top30_0050_v1/monthly/2026-10.json", "d0c22e477b64e4dd9e73b9c8412fdeaf8c91aa0f"),
    "reference": ("prices/2026-10-22.json", "111c4b7a94b802df83e5db31f1d21fa7f780acdd"),
    "start": ("prices/2026-10-27.json", "36ef3d6a0c50422d8fbacf8d119ced178be55664"),
    "oct": ("prices/2026-10-30.json", "6d5f908a6f4f97c8e177a2e6e979ebb4e4a033d7"),
    "nov": ("prices/2026-11-30.json", "1676c9ae68b56cb12d0bab9a1107b2cbdfda1309"),
    "etf_oct": ("benchmarks/0050/months/2026-10.json", "c81e57f5788b0e95348c532519ffe6d43d256717"),
    "etf_nov": ("benchmarks/0050/months/2026-11.json", "081d38ab45aa8703db28d96a8cb6cd072a96d2f6"),
}


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def load(root, entry):
    path, expected = entry
    raw = (root / "tw-market-data" / path).read_bytes()
    actual = hashlib.sha1(("blob %d\0" % len(raw)).encode() + raw).hexdigest()
    require(actual == expected, "GIT_BLOB_MISMATCH:" + path)
    return json.loads(raw)


def key(row):
    return row["market"], row["code"]


def index(rows, expected_date):
    out = {}
    for row in rows:
        require(row["date"] == expected_date, "QUOTE_DATE_MISMATCH")
        k = key(row)
        require(k not in out, "DUPLICATE_QUOTE")
        out[k] = row
    return out


def positive(v):
    return type(v) in (float, int) and math.isfinite(v) and v > 0


def pct(a, b):
    return 100 * (b / a - 1) if positive(a) and positive(b) else None


def summarize(values):
    matched = [x for x in values if x is not None]
    return dict(n=len(values), matched=len(matched),
                positive=sum(x > 0 for x in matched),
                mean_pct=statistics.fmean(matched) if matched and len(matched) == len(values) else None)


def diagnose(data):
    selection = data["selection"]
    rows = selection["research_top30"]
    require(selection["month"] == "2026-10" and len(rows) == 30
            and len({key(r) for r in rows}) == 30
            and all(r["rank"] == i and r["research_only_not_formal_Aplus"] is True
                    for i, r in enumerate(rows, 1)), "INVALID_FROZEN_SELECTION")
    signal = datetime.fromisoformat(selection["selection_committed_at_utc"])
    require(signal.tzinfo is not None and signal < datetime.fromisoformat(
        "2026-10-27T09:00:00+08:00"), "LATE_SELECTION")
    ref = index(data["reference"], "2026-10-22")
    start = index(data["start"], "2026-10-27")
    oct_end = index(data["oct"], "2026-10-30")
    nov_end = index(data["nov"], "2026-11-30")
    etf = {}
    for doc in (data["etf_oct"], data["etf_nov"]):
        require(doc["benchmark_id"] == "0050", "WRONG_BENCHMARK")
        for row in doc["rows"]:
            require(key(row) == ("TWSE", "0050") and row["date"] not in etf,
                    "INVALID_BENCHMARK_ROW")
            etf[row["date"]] = row
    observations = []
    for row in rows:
        k = key(row)
        require(row["frozen_reference_price_date"] == "2026-10-22"
                and positive(row["frozen_reference_close"])
                and ref.get(k, {}).get("close") == row["frozen_reference_close"],
                "FROZEN_REFERENCE_MISMATCH")
        a = start.get(k, {}).get("open")
        b = oct_end.get(k, {}).get("close")
        c = nov_end.get(k, {}).get("close")
        observations.append(dict(rank=row["rank"], market=k[0], code=k[1],
                                 oct_partial=pct(a, b), nov_calendar=pct(b, c),
                                 through_nov=pct(a, c)))
    a = etf.get("2026-10-27", {}).get("open")
    b = etf.get("2026-10-30", {}).get("close")
    c = etf.get("2026-11-30", {}).get("close")
    metrics = {}
    for name, benchmark in (("oct_partial", pct(a, b)),
                            ("nov_calendar", pct(b, c)),
                            ("through_nov", pct(a, c))):
        t10 = summarize([r[name] for r in observations[:10]])
        t30 = summarize([r[name] for r in observations])
        metrics[name] = dict(top10=t10, top30=t30, raw_0050_pct=benchmark,
                             top30_gap_pp=t30["mean_pct"] - benchmark
                             if t30["mean_pct"] is not None and benchmark is not None else None)
    ranking = []
    for k, end in nov_end.items():
        if k[1].isascii() and len(k[1]) == 4 and k[1].isdigit():
            change = pct(oct_end.get(k, {}).get("close"), end.get("close"))
            if change is not None:
                ranking.append((k, change))
    ranking.sort(key=lambda item: (-item[1], item[0]))
    chosen = {key(r) for r in rows}
    return dict(schema="FROZEN_SELECTION_RAW_DIAGNOSTIC_ONLY", source_commit=SOURCE,
                model=selection["model"], signal_at=selection["selection_committed_at_utc"],
                metrics=metrics, observations=observations,
                matched_four_digit_quote_rows=len(ranking),
                november_raw_top100_hits=[dict(market=k[0], code=k[1], raw_pct=v)
                                          for k, v in ranking[:100] if k in chosen],
                market_universe_pit_verified=False,
                corporate_actions_verified=False, fills_verified=False,
                formal_net_total_return_pct=None, certified_oos_periods_added=0,
                promotion_allowed=False,
                note="Raw prices, no verified execution, dividends or costs; no missing-leg imputation. "
                     "Do not tune or promote on this overlapping diagnostic.")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--root", type=Path, default=Path("."))
    args = p.parse_args()
    print(json.dumps(diagnose({k: load(args.root, v) for k, v in FILES.items()}),
                     ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
