"""Shadow-only Meta-Alpha lineage and paired factor-ablation contracts.

This is a companion to return_search, not a new optimizer. It validates
declared lineage and summarizes pre-registered, matched net-return cohorts.
Actual PIT receipts, portfolio fills and source hashes need upstream replay.
No statistical significance, deployment, trading or certification is implied.
"""
from datetime import datetime
from math import isfinite
from statistics import fmean

EFFECT = "RESEARCH_ONLY_NO_RANK_OR_APLUS_CHANGE"


def stamp(s):
    v = datetime.fromisoformat(s.replace("Z", "+00:00"))
    if v.utcoffset() is None:
        raise ValueError("timezone required")
    return v


def finite(x):
    return type(x) in (int, float) and isfinite(x)


def validate_lineage(weights, registry, group_caps):
    """Each active feature has a canonical signal and one shared group.

    E.g. base upside and its fixed EPS/PE haircut share one canonical signal.
    Aliases cannot be simultaneously active; related signals share a cap.
    Caps are declared hypotheses, never learned on test outcomes.
    """
    if (not weights or not all(finite(w) and 0 < w <= 1 for w in weights.values())
            or abs(sum(weights.values())-1) > 1e-9):
        raise ValueError("invalid weights")
    if not all(finite(v) and 0 < v <= 1 for v in group_caps.values()):
        raise ValueError("invalid group cap")
    groups, seen = {}, set()
    for name, w in weights.items():
        row = registry.get(name, {})
        signal, group = row.get("canonical_signal"), row.get("group")
        if not signal or group not in group_caps:
            raise ValueError("unregistered feature lineage")
        if signal in seen:
            raise ValueError("duplicate canonical signal")
        seen.add(signal)
        groups[group] = groups.get(group, 0.) + w
    if any(v > group_caps[k]+1e-9 for k,v in groups.items()):
        raise ValueError("group weight exceeds declared cap")
    return {"group_weights": groups, "effect": EFFECT,
            "predictive_power_certified": False}


def drop_factor(weights, name):
    """One-factor ablation, same relative weights for retained factors."""
    if name not in weights or len(weights) < 2:
        raise ValueError("invalid ablation")
    remaining = {k:v for k,v in weights.items() if k != name}
    total = sum(remaining.values())
    if not finite(total) or total <= 0:
        raise ValueError("invalid retained weights")
    return {k:v/total for k,v in remaining.items()}


def paired_ablation(*, registration, records, asof):
    """Compare baseline and one frozen challenger on non-overlapping windows.

    Every window must have both legs, identical universe/eligibility hashes,
    cost and benchmark identities, and strictly matched execution horizons.
    Upstream must verify the hashes and independently replay net returns.
    Missing legs invalidate the comparison instead of improving it by deletion.
    """
    cutoff, frozen = stamp(asof), stamp(registration["registered_at"])
    base, challenger = registration["baseline_id"], registration["challenger_id"]
    horizon = registration["holding_sessions"]
    if (not base or not challenger or base == challenger or type(horizon) is not int
            or horizon < 1 or frozen > cutoff):
        raise ValueError("invalid registration")
    for key in ("cost_policy_sha256", "benchmark_id", "eligibility_policy_sha256"):
        if not registration.get(key):
            raise ValueError("missing frozen policy")
    rows = sorted(records, key=lambda r: stamp(r["signal_at"]))
    previous = None
    ordinary, stress, dd, base_excess, challenger_excess = [], [], [], [], []
    for row in rows:
        signal, entry, exit_at, verified = (stamp(row[k]) for k in
            ("signal_at", "entry_at", "exit_at", "first_verified_at"))
        if not frozen < signal < entry <= exit_at <= verified <= cutoff:
            raise ValueError("invalid cohort clock")
        if previous is not None and signal <= previous:
            raise ValueError("overlapping cohort")
        previous = exit_at
        if row.get("holding_sessions") != horizon:
            raise ValueError("horizon mismatch")
        for key in ("cost_policy_sha256", "benchmark_id", "eligibility_policy_sha256"):
            if row.get(key) != registration[key]:
                raise ValueError("policy mismatch")
        if not row.get("eligible_universe_sha256") or set(row.get("legs", {})) != {base, challenger}:
            raise ValueError("missing paired evidence")
        b, c = row["legs"][base], row["legs"][challenger]
        for leg in (b,c):
            if (leg.get("eligible_universe_sha256") != row["eligible_universe_sha256"]
                    or not leg.get("execution_receipt_id")):
                raise ValueError("universe or execution mismatch")
            for key in ("net_return", "stress_net_return", "benchmark_net_return"):
                if not finite(leg.get(key)) or leg[key] < -1:
                    raise ValueError("invalid return")
            if not finite(leg.get("max_drawdown")) or not 0 <= leg["max_drawdown"] <= 1:
                raise ValueError("invalid drawdown")
        if b["benchmark_net_return"] != c["benchmark_net_return"]:
            raise ValueError("benchmark mismatch")
        ordinary.append(c["net_return"]-b["net_return"])
        stress.append(c["stress_net_return"]-b["stress_net_return"])
        dd.append(c["max_drawdown"]-b["max_drawdown"])
        base_excess.append(b["net_return"]-b["benchmark_net_return"])
        challenger_excess.append(c["net_return"]-c["benchmark_net_return"])
    avg = lambda x: fmean(x) if x else None
    return {"effect": EFFECT, "paired_periods": len(rows),
            "mean_net_return_delta": avg(ordinary),
            "mean_stress_net_return_delta": avg(stress),
            "mean_drawdown_delta": avg(dd),
            "baseline_mean_excess": avg(base_excess),
            "challenger_mean_excess": avg(challenger_excess),
            "positive_delta_periods": sum(v > 0 for v in ordinary),
            "statistical_significance": None, "source_replay_certified": False,
            "factor_removal_approved": False, "automatic_deployment": False}
