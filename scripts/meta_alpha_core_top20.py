"""Compare frozen research rankings on a common, upstream-verified nonfinancial universe."""
import argparse
import json
import math
from collections import defaultdict
from datetime import date, datetime
from statistics import mean

FACTORS = ("earnings_yield", "gross_profits_to_assets", "momentum_12_2_tr")


def percentiles(values):
    ordered = sorted(values.items(), key=lambda pair: pair[1])
    result = {}
    start = 0
    while start < len(ordered):
        end = start + 1
        while end < len(ordered) and ordered[end][1] == ordered[start][1]:
            end += 1
        rank = (start + end - 1) / (2 * (len(ordered) - 1)) if len(ordered) > 1 else 0.5
        for issuer, _ in ordered[start:end]:
            result[issuer] = rank
        start = end
    return result


def clock(value):
    result = datetime.fromisoformat(value)
    if result.utcoffset() is None:
        raise ValueError("Require timezone-aware publication and signal times")
    return result


def compare(snapshot):
    asof = clock(snapshot["as_of"])
    session = date.fromisoformat(snapshot["quote_session"])
    if session > asof.date() or snapshot["universe_verified"] is not True:
        raise ValueError("Invalid session or unverified historical universe")
    groups = defaultdict(list)
    seen = set()
    excluded = {}
    for row in snapshot["rows"]:
        issuer = row["issuer_id"]
        if issuer in seen:
            raise ValueError(f"Duplicate issuer: {issuer}")
        seen.add(issuer)
        if row.get("eligible_nonfinancial") is not True:
            reason = "outside_nonfinancial_universe"
        elif row.get("pit_verified") is not True or not row.get("latest_input_available_at"):
            reason = "unverified_inputs"
        elif clock(row["latest_input_available_at"]) > asof or row.get("quote_session") != session.isoformat():
            reason = "late_or_stale"
        elif not row.get("industry") or not all(type(row.get(k)) in (int, float) and math.isfinite(row[k]) for k in FACTORS):
            reason = "missing_factor_or_industry"
        else:
            groups[row["industry"]].append(row)
            continue
        excluded[issuer] = reason
    rankings = {"value_quality": [], "value_quality_momentum": []}
    momentum = percentiles({r["issuer_id"]: r[FACTORS[2]] for group in groups.values() for r in group})
    for rows in groups.values():
        ranks = [percentiles({r["issuer_id"]: r[k] for r in rows}) for k in FACTORS[:2]]
        for row in rows:
            issuer = row["issuer_id"]
            pair = [r[issuer] for r in ranks]
            for name, score in (("value_quality", mean(pair)), ("value_quality_momentum", mean([*pair, momentum[issuer]]))):
                rankings[name].append({"issuer_id": issuer, "score": score})
    for name, items in rankings.items():
        rankings[name] = sorted(items, key=lambda x: (-x["score"], x["issuer_id"]))[:20]
    return {"as_of": snapshot["as_of"], "quote_session": session.isoformat(),
            "eligible_count": len(momentum), "excluded": excluded, "top20": rankings,
            "status": "research_only", "net_total_return": None}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", help="JSON with as_of, quote_session, universe_verified and rows")
    args = parser.parse_args()
    with open(args.snapshot, encoding="utf-8") as source:
        print(json.dumps(compare(json.load(source)), ensure_ascii=False, indent=2))
