"""Anti-Alpha: conservative non-financial issuer review overlay.

Inputs are decimal ratios or year-over-year fractional growth. Thresholds are
research hypotheses, not fitted probabilities or production vetoes. Each
observation must carry its own availability time and receipt ID.
"""
from scripts.alpha_dna import instant, number

EFFECT = "SHADOW_RESEARCH_ONLY_NO_APLUS_OR_RANK_CHANGE"
METRICS = ("revenue_yoy", "operating_cashflow_yoy", "ar_yoy", "inventory_yoy",
           "insider_net_sell_pct", "pledged_share_pct", "oneoff_profit_share",
           "roic", "wacc", "capex_to_revenue", "utilization_yoy")


def assess(*, asof, industry_scope, observations):
    """Missing or late data cannot be classified as low risk.

    Non-financial industrial issuers only in this prototype. All percentage
    inputs use decimals (0.20 = 20%). Upstream must verify receipt authenticity,
    reporting-period comparability, and industry-specific applicability.
    """
    cutoff = instant(asof)
    result = {"effect": EFFECT, "formal_veto": False,
              "historical_PIT_certified": False, "risk_probability": None}
    if industry_scope != "nonfinancial_industrial":
        return dict(result, tier="OUT_OF_SCOPE", flags=[], missing=list(METRICS))
    valid = {}
    for name in METRICS:
        row = observations.get(name)
        if not isinstance(row, dict):
            continue
        try:
            v = row["value"]
            if (number(v) and row.get("receipt_id")
                    and instant(row["observed_at"]) <= instant(row["available_at"]) <= cutoff
                    and (name not in ("pledged_share_pct", "capex_to_revenue", "wacc")
                         or v >= 0)
                    and (name != "pledged_share_pct" or v <= 1)):
                valid[name] = v
        except (KeyError, ValueError, TypeError, AttributeError):
            continue
    missing = sorted(set(METRICS)-set(valid))
    flags = []

    def flag(name, fields, predicate):
        if all(k in valid for k in fields) and predicate(*(valid[k] for k in fields)):
            flags.append(name)

    flag("CASHFLOW_DIVERGENCE", ("revenue_yoy", "operating_cashflow_yoy"),
         lambda r, c: r > 0 and c < -.20)
    flag("RECEIVABLES_OUTPACE_SALES", ("ar_yoy", "revenue_yoy"),
         lambda a, r: a > .15 and a-r > .20)
    flag("INVENTORY_DEMAND_DIVERGENCE", ("inventory_yoy", "revenue_yoy"),
         lambda i, r: i > .15 and r <= 0)
    flag("INSIDER_NET_SELLING", ("insider_net_sell_pct",), lambda s: s >= .0075)
    flag("PLEDGE_REVIEW", ("pledged_share_pct",), lambda p: p >= .30)
    flag("ONEOFF_DEPENDENCE", ("oneoff_profit_share",), lambda o: o >= .50)
    flag("NEGATIVE_ECONOMIC_SPREAD", ("roic", "wacc"), lambda r, w: r < w)
    flag("EXPANSION_WITH_WEAK_UTILIZATION", ("capex_to_revenue", "utilization_yoy"),
         lambda c, u: c >= .15 and u < -.10)
    tier = ("HIGH_REVIEW" if len(flags) >= 2 else "WATCH_REVIEW" if flags
            else "UNKNOWN" if missing else "NO_OBSERVED_FLAG")
    return dict(result, tier=tier, flags=flags, missing=missing,
                complete_observations=not missing,
                eligible_for_production_veto=False)
