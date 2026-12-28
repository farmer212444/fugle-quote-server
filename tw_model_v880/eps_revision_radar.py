"""Research-only independent EPS revision radar. No trading or certification.

Inputs must be immutable archived forecast vintages. Declared timestamps and
source identifiers are necessary, not independent proof of PIT authenticity.
No future observations, consensus EPS, or cross-year revisions are permitted.
"""
from datetime import datetime, timezone
from math import isfinite


def _time(value):
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("TIMEZONE_REQUIRED")
    return parsed.astimezone(timezone.utc)


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(value):
        raise ValueError("FINITE_NUMBER_REQUIRED")
    return float(value)


def _eps(s):
    revenue, margin, expenses, nonoperating, tax, shares = (
        _number(s[k]) for k in ("revenue", "gross_margin", "operating_expenses",
                               "nonoperating_net", "tax_rate", "weighted_shares"))
    minority = _number(s["noncontrolling_net_income"])
    if revenue < 0 or expenses < 0 or shares <= 0 or not -1 <= margin <= 1 or not 0 <= tax <= 1:
        raise ValueError("INVALID_BRIDGE")
    # Conservative simplified tax convention: no tax benefit on losses.
    pretax = revenue * margin - expenses + nonoperating
    eps = (pretax - max(pretax, 0) * tax - minority) / shares
    return _number(eps)


def radar(vintages, *, asof, symbol, fiscal_year):
    """Return latest two eligible vintages and EPS changes; null if insufficient.

    Revenue, expenses, nonoperating, minority and shares must use consistent
    currency/unit conventions; caller must verify source authenticity.
    """
    cutoff = _time(asof)
    eligible = []
    seen = set()
    for v in vintages:
        if v["symbol"] != symbol or v["fiscal_year"] != fiscal_year:
            continue
        issued = _time(v["issued_at"])
        if issued > cutoff:
            continue
        if v["method"] != "independent_operating_bridge":
            raise ValueError("NON_INDEPENDENT_FORECAST")
        if issued in seen:
            raise ValueError("DUPLICATE_VINTAGE")
        seen.add(issued)
        evidence = v["sources"]
        if not evidence:
            raise ValueError("MISSING_SOURCE")
        for source in evidence:
            if not isinstance(source["id"], str) or not source["id"].strip():
                raise ValueError("MISSING_SOURCE_ID")
            if _time(source["available_at"]) > issued:
                raise ValueError("LOOKAHEAD_SOURCE")
        scenarios = {k: _eps(v["scenarios"][k]) for k in ("bear", "base", "bull")}
        if not scenarios["bear"] <= scenarios["base"] <= scenarios["bull"]:
            raise ValueError("UNORDERED_SCENARIOS")
        eligible.append((issued, scenarios))
    eligible.sort(key=lambda x: x[0])
    result = {"symbol": symbol, "fiscal_year": fiscal_year,
              "status": "INSUFFICIENT_VINTAGES", "eligible_count": len(eligible),
              "current": None, "previous": None, "base_delta": None,
              "base_revision_fraction": None, "research_only": True,
              "pit_authenticity_verified": False}
    if eligible:
        issued, scenarios = eligible[-1]
        result["current"] = {"issued_at": issued.isoformat(), "eps": scenarios}
    if len(eligible) < 2:
        return result
    issued, previous = eligible[-2]
    current = eligible[-1][1]
    delta = _number(current["base"] - previous["base"])
    result.update(status="RESEARCH_SIGNAL",
                  previous={"issued_at": issued.isoformat(), "eps": previous},
                  base_delta=delta,
                  base_revision_fraction=_number(delta / previous["base"]) if previous["base"] > 0 else None)
    return result
