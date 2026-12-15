"""Run python -m alphamax.annual BUNDLE YYYY-MM-DD [--top 10].

Research challenger. Equal date weight, centered percentile features, ridge
on within-date net returns. Scores are relative, never absolute forecasts.
Execution eligibility must be known at decision time. Dates with incomplete
outcomes remain visible and never contribute partial training examples.
"""
import argparse
import json
from collections import defaultdict
from statistics import fmean

from .core import (FEATURES, ContractError, TradingCosts, _assert_feature_pit,
                   _assert_12m_label_maturities, _research_asof_date, _solve,
                   load_bundle, parse_date)

K = len(FEATURES)


def ranks(values):
    order = sorted(range(len(values)), key=values.__getitem__)
    result = [0.] * len(order)
    i = 0
    while i < len(order):
        j = i + 1
        while j < len(order) and values[order[j]] == values[order[i]]:
            j += 1
        for index in order[i:j]:
            result[index] = (i + j - len(order)) / len(order)
        i = j
    return result


def annual(rows, asof, top=10, costs=None):
    cutoff = _research_asof_date(asof)
    if type(top) is not int or top < 1:
        raise ContractError("INVALID_TOP")
    costs = costs or TradingCosts()
    _assert_12m_label_maturities(rows)
    groups = defaultdict(list)
    for row in rows:
        if parse_date(row["signal_date"]) <= cutoff:
            _assert_feature_pit(row)
            groups[row["signal_date"]].append(row)

    # Schedule complete cross sections by last publication, not signal order.
    events = []
    skipped = defaultdict(list)
    for day, group in sorted(groups.items()):
        pool = sorted((r for r in group if r["execution_possible"]),
                      key=lambda r: r["code"])
        if len(pool) < 2:
            skipped["small"].append(day)
            continue
        x = list(zip(*(ranks([r["features"][f] for r in pool]) for f in FEATURES)))
        ready = max(r.get("label_available_at") or "unknown" for r in group)
        events.append((day, pool, x, ready))
    queue = iter(sorted((e for e in events if e[3] <= asof), key=lambda e: e[3]))
    pending = next(queue, None)
    gram = [[0.] * K for _ in FEATURES]
    rhs = [0.] * K
    dates = count = 0
    names = set()
    results = []
    picks = []
    for day, pool, x, ready in events:
        while pending and pending[3] < day:
            _, past, design, _ = pending
            y = [costs.net(r["total_return_12m"]) for r in past]
            center = fmean(y)
            for vector, outcome in zip(design, y):
                for i, a in enumerate(vector):
                    rhs[i] += a * (outcome - center) / len(y)
                    for j, b in enumerate(vector):
                        gram[i][j] += a * b / len(y)
            dates += 1
            count += len(y)
            names.update(r["code"] for r in past)
            pending = next(queue, None)
        if dates < 8 or count < 80 or len(names) < 8:
            skipped["warmup"].append(day)
            continue
        if len(pool) < top:
            skipped["undersized"].append(day)
            continue
        # Fixed penalty, approximately one rank-feature variance per date.
        beta = _solve([[v + (dates / 3 if i == j else 0)
                        for j, v in enumerate(line)] for i, line in enumerate(gram)], rhs[:])
        scores = [sum(a*b for a, b in zip(vector, beta)) for vector in x]
        order = sorted(range(len(pool)), key=lambda i: -scores[i])
        if top < len(pool) and scores[order[top-1]] == scores[order[top]]:
            skipped["cutoff_tie"].append(day)
            continue
        selected = order[:top]
        codes = [pool[i]["code"] for i in selected]
        if day == asof:
            picks = [{"code": pool[i]["code"], "relative_score": scores[i]} for i in selected]
        if ready > asof:
            skipped["incomplete_or_immature"].append(day)
            continue
        net = [costs.net(r["total_return_12m"]) for r in pool]
        portfolio = fmean(net[i] for i in selected)
        results.append(dict(signal_date=day, available=ready, codes=codes,
                            net=portfolio, excess=portfolio-fmean(net), training_dates=dates))
    independent = []
    for result in results:
        if not independent or result["signal_date"] > independent[-1]["available"]:
            independent.append(result)
    return dict(status="RESEARCH_ONLY" if results else "NO_MATURE_OOS",
                asof=asof, picks=picks, skipped=dict(skipped), cohorts=results,
                nonoverlap_dates=[r["signal_date"] for r in independent],
                mean_net=fmean(r["net"] for r in independent) if independent else None,
                mean_excess=fmean(r["excess"] for r in independent) if independent else None,
                benchmark="eligible equal-weight net", costs=vars(costs))


def compare(rows, report, top):
    """Run slower baseline only on request. Pair identical signal dates."""
    from .core import walk_forward
    baseline = walk_forward(rows, report["asof"], TradingCosts(**report["costs"]), top)
    old = {c["signal_date"]: c["selected_mean_net_return"] for c in baseline["cohorts"]}
    dates = set(report["nonoverlap_dates"])
    paired = [dict(day=c["signal_date"], challenger=c["net"], baseline=old[c["signal_date"]])
              for c in report["cohorts"] if c["signal_date"] in dates and c["signal_date"] in old]
    differences = [p["challenger"] - p["baseline"] for p in paired]
    return dict(paired=paired, mean_delta=fmean(differences) if paired else None,
                worst_delta=min(differences, default=None))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle")
    parser.add_argument("asof")
    parser.add_argument("--top", type=int, default=10)
    parser.add_argument("--compare", action="store_true")
    args = parser.parse_args()
    _research_asof_date(args.asof)
    records = load_bundle(args.bundle)[1]
    output = annual(records, args.asof, args.top)
    if args.compare:
        output["comparison"] = compare(records, output, args.top)
    print(json.dumps(output, indent=2))
