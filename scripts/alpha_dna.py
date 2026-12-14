"""AlphaDNA: retrospective, point-in-time cohort research; never a trading signal.

Inputs are supplied by an upstream archive. Receipt IDs are required but their
authenticity and completeness must be verified upstream before real research.
No production rank, return or A+ certification is emitted.
"""
from datetime import datetime, timedelta
from math import isfinite
from statistics import mean

WINDOWS = (30, 60, 90, 180)
EFFECT = "SHADOW_RESEARCH_ONLY"


def instant(value):
    t = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if t.utcoffset() is None:
        raise ValueError("timezone required")
    return t


def number(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and isfinite(x)


def unique(rows):
    result = {}
    for row in rows:
        code = row["code"]
        if not isinstance(code, str) or not code or code in result:
            raise ValueError("invalid or duplicate issuer")
        result[code] = row
    return result


def compare_cohorts(*, formation_at, outcome_end, universe_codes, returns,
                    snapshots, feature_names, top_n=100):
    """One historical formation cohort; outcomes are labels, never features.

    Returns must cover the supplied historical eligible universe (including
    delisted stocks) and share the exact entry/exit convention. Each horizon
    uses the latest available snapshot at or before formation minus N days.
    Deterministic controls match sector and pre-existing size bucket, without
    replacement within each tail. The caller must verify all receipt hashes.
    """
    formation, end = instant(formation_at), instant(outcome_end)
    codes = list(universe_codes)
    names = tuple(feature_names)
    if (end <= formation or type(top_n) is not int or top_n < 1
            or len(codes) != len(set(codes)) or len(codes) < 2 * top_n + 1
            or not names or len(names) != len(set(names))):
        raise ValueError("invalid cohort")
    labels = unique(returns)
    if set(labels) != set(codes):
        raise ValueError("incomplete historical return universe")
    for row in labels.values():
        if (row.get("formation_at") != formation_at
                or row.get("outcome_end") != outcome_end
                or not row.get("receipt_id")
                or row.get("return_kind") != "net_total_return"
                or not number(row.get("net_total_return"))
                or row["net_total_return"] < -1):
            raise ValueError("invalid outcome label")
    ordered = sorted(codes, key=lambda c: (labels[c]["net_total_return"], c))
    tails = {"losers": ordered[:top_n], "winners": ordered[-top_n:]}
    middle = sorted(set(codes) - set(tails["losers"]) - set(tails["winners"]))
    history = {c: [] for c in codes}
    seen = set()
    for row in snapshots:
        c = row["code"]
        if c not in history:
            raise ValueError("snapshot outside historical universe")
        observed, available = instant(row["observed_at"]), instant(row["available_at"])
        key = (c, observed, available)
        if key in seen or observed > available or not row.get("receipt_id"):
            raise ValueError("invalid or duplicate snapshot")
        seen.add(key)
        history[c].append((observed, available, row))
    results = {}
    for days in WINDOWS:
        cutoff = formation - timedelta(days=days)
        eligible = {}
        for c, rows in history.items():
            candidates = [x for x in rows if x[1] <= cutoff]
            if candidates:
                eligible[c] = max(candidates, key=lambda x: (x[0], x[1]))[2]
        window = {}
        for tail, members in tails.items():
            used = set()
            pairs = []
            for c in sorted(members):
                a = eligible.get(c)
                if not a or not a.get("sector") or not a.get("size_bucket"):
                    continue
                match = next((d for d in middle if d not in used and d in eligible
                              and eligible[d].get("sector") == a["sector"]
                              and eligible[d].get("size_bucket") == a["size_bucket"]), None)
                if match is not None:
                    used.add(match)
                    pairs.append((c, match))
            features = {}
            for name in names:
                diffs = []
                for c, d in pairs:
                    a = eligible[c].get("features", {}).get(name)
                    b = eligible[d].get("features", {}).get(name)
                    if number(a) and number(b):
                        diffs.append(a - b)
                features[name] = {"paired_count": len(diffs),
                                  "mean_difference": mean(diffs) if diffs else None}
            window[tail] = {"tail_count": len(members), "matched_count": len(pairs),
                            "unmatched_count": len(members)-len(pairs),
                            "pairs": pairs, "features": features}
        results[days] = window
    return {"effect": EFFECT, "historical_PIT_certified": False,
            "universe_certified": False, "predictive_power_certified": False,
            "formation_at": formation_at, "outcome_end": outcome_end,
            "universe_count": len(codes), "top_n": top_n, "windows": results}
