"""Offline study: python scripts/insider_net_study.py returns.csv snapshot1.json ...

Use archived insider_marketwide_latest.json snapshots, never reconstructed as-of
dates. CSV columns code,date,index are daily positive total-return index levels
(including corporate actions and delisting proceeds carried forward). Supply all
trading dates through the last exit for every constituent. Reject incomplete
cohorts instead of dropping individual names. Descriptive gross returns only.
"""
import calendar
import csv
import datetime as dt
import json
import math
import statistics
from pathlib import Path

if __package__:
    from .insider_marketwide import TW, months_ending
else:
    from insider_marketwide import TW, months_ending


def study(snapshots, levels, base_scores=None):
    dates = sorted(levels)
    cohorts = {}
    for snap in snapshots:
        signal = snap.get("rolling_net_12m")
        if not signal or not signal["eligible"]:
            continue
        stamp = dt.datetime.fromisoformat(snap["attempted_at_utc"])
        if not stamp.tzinfo:
            raise ValueError("missing timezone")
        day = stamp.astimezone(TW).date()
        if signal["months"] != months_ending(day, 12):
            raise ValueError("stale or future window")
        key = signal["months"][-1]
        if key not in cohorts or stamp < cohorts[key][0]:
            cohorts[key] = stamp, day, signal["rows"]
    results = []
    for key, (_, day, rows) in sorted(cohorts.items())[-60:]:
        entry = next((d for d in dates if d > day), None)
        if entry is None:
            continue
        pool = {c: r for c, r in rows.items() if r["grade"] is not None}
        buyers = sorted((c for c in pool if pool[c]["net_pct"] > 0),
                        key=lambda c: (-pool[c]["net_pct"], -pool[c]["net_3m_pct"], c))
        groups = {"top_decile": buyers[:math.ceil(len(pool)/10)],
                  "net_positive": buyers,
                  "six_consecutive": [c for c in buyers if pool[c]["longest_streak"] >= 6],
                  "net_sellers": [c for c in pool if pool[c]["net_pct"] < 0]}
        # Optional archived 0-100 baseline at or before the snapshot.
        scores = (base_scores or {}).get(stamp, {})
        if pool and pool.keys() <= scores.keys():
            if any(not 0 <= scores[c] <= 100 for c in pool):
                raise ValueError("baseline out of range")
            strength = {"S+":100, "S":90, "A+":80, "A":70, "B":60,
                        "C":55, "NEUTRAL":50, "D":0}
            groups["base20"] = sorted(pool, key=lambda c: (-scores[c], c))[:20]
            groups["blend20"] = sorted(pool, key=lambda c: (
                -(0.8*scores[c]+0.2*strength[pool[c]["grade"]]), c))[:20]
        for horizon in (3, 6, 12):
            year, month = divmod(entry.year*12+entry.month-1+horizon, 12)
            target = dt.date(year, month+1, min(entry.day, calendar.monthrange(year, month+1)[1]))
            exit_day = next((d for d in dates if d >= target), None)
            if not exit_day:
                continue
            result = dict(month=key, horizon=horizon, entry=str(entry), exit=str(exit_day))
            if any(c not in levels[d] for c in pool for d in (entry, exit_day)):
                results.append(dict(result, status="INCOMPLETE_PRICES"))
                continue
            returns = {c: levels[exit_day][c]/levels[entry][c]-1 for c in pool}
            benchmark = statistics.mean(returns.values())
            for name, codes in groups.items():
                if codes:
                    mean = statistics.mean(returns[c] for c in codes)
                    results.append(dict(result, group=name, count=len(codes), gross=mean,
                                        equal_weight_pool=benchmark, excess=mean-benchmark))
    return results


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("returns")
    parser.add_argument("snapshots", nargs="+")
    parser.add_argument("--baseline", help="CSV snapshot_utc,available_utc,code,score")
    args = parser.parse_args()
    levels = {}
    with open(args.returns, encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            daily = levels.setdefault(dt.date.fromisoformat(row["date"]), {})
            value = float(row["index"])
            if not math.isfinite(value) or value <= 0 or row["code"] in daily:
                raise ValueError("invalid or duplicate index")
            daily[row["code"]] = value
    scores = {}
    if args.baseline:
        with open(args.baseline, encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                stamp = dt.datetime.fromisoformat(row["snapshot_utc"])
                available = dt.datetime.fromisoformat(row["available_utc"])
                if not stamp.tzinfo or not available.tzinfo or available > stamp:
                    raise ValueError("baseline not available")
                if row["code"] in scores.setdefault(stamp, {}):
                    raise ValueError("duplicate baseline")
                scores[stamp][row["code"]] = float(row["score"])
    print(json.dumps(study([json.loads(Path(p).read_text()) for p in args.snapshots], levels, scores),
                     indent=2, allow_nan=False))
