#!/usr/bin/env python3
"""Finite annual review scorecard, not a return backtester or an A+ certifier.

Summarizes the existing pipeline's verified prospective outcomes and, optionally,
a provider-generated five-calendar-year historical summary for diagnostic review only.
External source authenticity and licensed coverage require independent review.
"""
import argparse
import gzip
import datetime as dt
import json
import math
from pathlib import Path

PROTOCOL = "LEAN_ANNUAL_REVIEW_V2"
MIN_WINDOWS = 12  # prospective scorecard only
# Freeze the last five complete years at protocol adoption. Never roll on rerun.
HISTORY = (2021, 2022, 2023, 2024, 2025)
TAIPEI = dt.timezone(dt.timedelta(hours=8))
MIN_WIN_RATE = 0.80
EXPECTED = dict(family="lean_value", weights={"reported_earnings_yield_pct": 1},
                stock_count=15, holding_sessions=252, minimum_adv20_ntd=12_000_000,
                sector_cap=0.25)
REGIMES = {"UP", "SIDEWAYS", "DOWN"}


def aware(value):
    d = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    if d.tzinfo is None:
        raise ValueError("NAIVE_CLOCK")
    return d


def number(value):
    return type(value) in (int, float) and math.isfinite(value)


def annual_scorecard(windows, *, historical=False):
    """Evaluate predetermined, nonoverlapping windows from a reviewed source.

    This is a conservative descriptive hurdle, not a statistical p-value,
    independent annual samples assumption, or an automatic promotion.
    """
    rows = sorted(windows, key=lambda row: aware(row["signal_at"]))
    previous = None
    regimes = set()
    wins = 0
    base, stress = [], []
    total_loss = False
    drawdowns_ok = True
    for row in rows:
        start, end = aware(row["signal_at"]), aware(row["exit_at"])
        if not start < end or (previous is not None and start <= previous):
            raise ValueError("INVALID_OR_OVERLAPPING_WINDOWS")
        previous = end
        regime = row["market_regime"]
        if regime not in REGIMES:
            raise ValueError("UNKNOWN_MARKET_REGIME")
        regimes.add(regime)
        for name in ("net_return", "benchmark_net_return", "stress_net_return",
                     "stress_benchmark_net_return"):
            value = row[name]
            if not number(value) or value < -1 or ("benchmark" in name and value <= -1):
                raise ValueError("INVALID_RETURN")
        a, b = row["net_return"], row["benchmark_net_return"]
        sa, sb = row["stress_net_return"], row["stress_benchmark_net_return"]
        wins += a > b
        if a == -1 or sa == -1:
            total_loss = True
        else:
            base.append(math.log1p(a) - math.log1p(b))
            stress.append(math.log1p(sa) - math.log1p(sb))
        for name in ("model_max_drawdown", "benchmark_max_drawdown"):
            if not number(row[name]) or not 0 <= row[name] <= 1:
                raise ValueError("INVALID_DRAWDOWN")
        drawdowns_ok &= row["model_max_drawdown"] <= row["benchmark_max_drawdown"]
    n = len(rows)
    def robust(values):
        return len(values) >= 2 and sum(values) > 0 and sum(values) - max(values) > 0
    required = len(HISTORY) if historical else MIN_WINDOWS
    hurdles = dict(
        beats_0050_in_at_least_80pct=n >= required and wins / n >= MIN_WIN_RATE,
        up_and_down_entry_regimes={"UP", "DOWN"} <= regimes,
        positive_excess_including_cost_stress=not total_loss and robust(base) and robust(stress),
        drawdown_never_worse_than_matched_0050=n > 0 and drawdowns_ok,
        no_total_loss=not total_loss,
    )
    if historical:
        hurdles["exactly_five_calendar_years"] = n == required
    else:
        hurdles["at_least_12_nonoverlapping_windows"] = n >= required
    return dict(windows=n, winning_windows=wins, win_fraction=wins/n if n else None,
                entry_regimes=sorted(regimes), sum_log_excess=sum(base) if n and not total_loss else None,
                stress_sum_log_excess=sum(stress) if n and not total_loss else None,
                hurdles=hurdles, descriptive_hurdles_met=all(hurdles.values()),
                statistical_significance_claimed=False)


def historical_diagnostic(summary):
    """A provider aggregate is never accepted as authenticated PIT evidence."""
    if summary.get("schema") != "LEAN_ANNUAL_PROVIDER_SUMMARY_V2":
        raise ValueError("UNSUPPORTED_PROVIDER_SUMMARY")
    if not isinstance(summary.get("provider"), str) or not summary["provider"].strip():
        raise ValueError("PROVIDER_REQUIRED")
    if summary.get("strategy") != dict(EXPECTED, holding_sessions="CALENDAR_YEAR"):
        raise ValueError("PROVIDER_STRATEGY_MISMATCH")
    rows = summary["windows"]
    if len(rows) != len(HISTORY):
        raise ValueError("PROVIDER_REQUIRES_FIVE_COMPLETE_YEARS")
    for year, row in zip(HISTORY, rows):
        start = aware(row["signal_at"]).astimezone(TAIPEI)
        end = aware(row["exit_at"]).astimezone(TAIPEI)
        # Check calendar structure and internal consistency.
        # Calendar authenticity still requires independent verification.
        days = [dt.date.fromisoformat(d) for d in row["trading_dates"]]
        if (len(days) < 220 or len(days) > 262 or days != sorted(set(days)) or
                days[0].year != year or days[-1].year != year or
                days[0] > dt.date(year, 1, 7) or days[-1] < dt.date(year, 12, 25) or
                days[0] != start.date() or days[-1] != end.date() or
                start.time() < dt.time(13, 30) or end.time() != dt.time(13, 30)):
            raise ValueError("PROVIDER_CALENDAR_OR_YEAR_MISMATCH")
        if (type(row.get("holding_sessions")) is not int or
                row["holding_sessions"] != len(days) - 1 or len(days) < 2):
            raise ValueError("PROVIDER_SESSION_COUNT_MISMATCH")
    report = annual_scorecard(rows, historical=True)
    report.update(provider=summary["provider"], provider_source_authenticity_verified=False,
                  pit_revisions_universe_and_execution_verified=False,
                  completeness_and_calendar_independently_verified=False,
                  retrospective_only=True)
    return report


def first_forward_window(tests):
    if not tests:
        return None
    row = min(tests, key=lambda t: aware(t["signal_at"]))
    return dict(
        signal_at=row["signal_at"], exit_at=row["exit_at"],
        beats_0050=row["net_return"] > row["benchmark_net_return"],
        beats_0050_after_cost_stress=row["stress_net_return"] > row["stress_benchmark_net_return"],
        drawdown_not_worse=row["model_max_drawdown"] <= row["benchmark_max_drawdown"],
        no_total_loss=min(row["net_return"], row["stress_net_return"]) > -1,
    )


def build(report, provider_summary=None):
    result = dict(schema=PROTOCOL, asof_price_date=report.get("asof_price_date"),
                  source_observed_at=report.get("observed_at"),
                  previous_60_window_inference_policy_overridden=False,
                  external_historical_replay_status="AWAITING_AUTHORIZED_PIT_PROVIDER_AND_REVIEW",
                  historical_replay_is_true_prospective_oos=False,
                  issuer_13_gates_unchanged=True, formal_Aplus_created=0,
                  automatic_deployment=False, trade_orders_created=0,
                  historical_calendar_years=list(HISTORY),
                  historical_required_windows=len(HISTORY),
                  prospective_scorecard=None, first_prospective_window=None,
                  historical_diagnostic=None, source_errors=[],
                  strategy_review_status="AWAITING_FIXED_STRATEGY_REPORT")
    if provider_summary is not None:
        try:
            result["historical_diagnostic"] = historical_diagnostic(provider_summary)
            result["external_historical_replay_status"] = "PROVIDER_SUMMARY_RECEIVED_UNAUTHENTICATED_MANUAL_AUDIT_REQUIRED"
        except (ValueError, TypeError, KeyError, AttributeError) as exc:
            result["external_historical_replay_status"] = "INVALID_PROVIDER_SUMMARY"
            result["source_errors"].append(str(exc))
    params = report.get("parameters", [])
    if (report.get("schema") != "RETURN_MODEL_SEARCH_STATUS_V1" or
        report.get("parameter_count") != 1 or len(params) != 1 or
        any(params[0].get(k) != v for k, v in EXPECTED.items())):
        return result
    horizons = report.get("horizon_reports", [])
    if len(horizons) != 1 or horizons[0].get("holding_sessions") != 252:
        result["source_errors"].append("WRONG_HORIZON")
        result["strategy_review_status"] = "BLOCKED_SOURCE_REVIEW"
        return result
    h = horizons[0]
    tests = h.get("walk_forward_tests", [])
    if h.get("verified_return_periods") != len(tests) or h.get("walk_forward_test_periods") != len(tests):
        result["source_errors"].append("VERIFIED_WINDOW_COUNT_MISMATCH")
    if any(t.get("selected_parameter_id") != params[0].get("parameter_id") for t in tests):
        result["source_errors"].append("WRONG_PARAMETER_IN_OUTCOME")
    for field in ("feature_source_errors", "calendar_errors", "regime_source_errors"):
        if field not in report or report[field]:
            result["source_errors"].append(field.upper())
    for field in ("rejected_cohorts", "rejected_test_periods"):
        if field not in h or h[field]:
            result["source_errors"].append(field.upper())
    if "pending_cohorts" not in h or any(
        item.get("status") != "AWAITING_FUTURE_HOLDING_SESSIONS_OR_CALENDAR"
        for item in h.get("pending_cohorts", [])
    ):
        result["source_errors"].append("MATURED_OR_UNKNOWN_PENDING_COHORT")
    try:
        observed = aware(report["observed_at"])
        if any(aware(t["exit_at"]) > observed for t in tests):
            raise ValueError("FUTURE_OUTCOME")
        result["prospective_scorecard"] = annual_scorecard(tests)
        result["first_prospective_window"] = first_forward_window(tests)
    except (ValueError, TypeError, KeyError, AttributeError) as exc:
        result["source_errors"].append(str(exc))
    if result["source_errors"]:
        result["strategy_review_status"] = "BLOCKED_SOURCE_REVIEW"
    elif not tests:
        result["strategy_review_status"] = "AWAITING_FIRST_PROSPECTIVE_OUTCOME"
    elif all(result["first_prospective_window"][key] for key in
             ("beats_0050", "beats_0050_after_cost_stress", "drawdown_not_worse", "no_total_loss")):
        historical = result["historical_diagnostic"]
        result["strategy_review_status"] = ("BOTH_DIAGNOSTIC_HURDLES_MET_MANUAL_REVIEW_ONLY"
            if historical and historical["descriptive_hurdles_met"]
            else "FIRST_FORWARD_WINDOW_MET_AWAITING_HISTORICAL_AUDIT")
    else:
        result["strategy_review_status"] = "FIRST_FORWARD_WINDOW_DID_NOT_MEET_HURDLES"
    return result


def research_lane(report, review, full):
    """Intersect only same-vintage fixed selections with valuation evidence."""
    result = dict(status="WAITING_FOR_FIXED_SCREEN", candidates=[], exclusions={},
                  formal_Aplus_created=0, trade_orders_created=0,
                  minimum_scenario_upside_pct=30, certified=False)
    if review["strategy_review_status"] == "AWAITING_FIXED_STRATEGY_REPORT":
        return result
    if review["source_errors"]:
        return dict(result, status="SOURCE_REVIEW_REQUIRED")
    current = report.get("current_research_screens") or {}
    screens = current.get("screens", [])
    if (not report.get("experiment_id") or current.get("experiment_id") != report["experiment_id"]
            or len(screens) != 1 or screens[0].get("inputs_ready") is not True
            or screens[0].get("parameter") != report["parameters"][0]):
        return dict(result, status="SCREEN_NOT_READY")
    for k in ("estimate_vintage", "model", "asof_price_date"):
        if not report.get(k) or any(d.get(k) != report[k] for d in (full, current)):
            return dict(result, status="MISSING_OR_MISMATCHED_VINTAGE")
    rows = full.get("all_model_rows", [])
    index = {(r["market"], r["code"]): r for r in rows}
    positions = screens[0]["positions"]
    keys = [(p["market"], p["code"]) for p in positions]
    if (len(index) != len(rows) or len(set(keys)) != len(keys)
            or len(keys) > EXPECTED["stock_count"] or not set(keys) <= index.keys()):
        return dict(result, status="ISSUER_JOIN_REVIEW_REQUIRED")
    for p, key in zip(positions, keys):
        r = index[key]
        v = r.get("scenario_upside_pct")
        cert = r.get("certification") or {}
        price = p.get("reference_close")
        if (not price or price != r.get("reference_close") or
                p.get("price_date") != report["asof_price_date"] or
                r.get("price_date") != p["price_date"]):
            reason = "PRICE_MISMATCH"
        elif (r.get("rankable") is not True or r.get("recommendation_blocked") is not False
              or r.get("exclusion_reasons") or cert.get("gates_failed")):
            reason = "RISK_OR_ELIGIBILITY"
        elif type(v) not in (float, int) or not math.isfinite(v) or v < 30:
            reason = "MISSING_OR_BELOW_30_PERCENT"
        else:
            result["candidates"].append(dict(market=key[0], code=key[1], name=p.get("name"),
                reference_close=price, scenario_upside_pct=v,
                bear_upside_pct=(r.get("bear") or {}).get("price_upside_pct"),
                pending_gates=cert.get("gates_pending"), warnings=r.get("warning_flags"),
                formal_Aplus=False))
            continue
        result["exclusions"][":".join(key)] = reason
    return dict(result, status="RESEARCH_ONLY", experiment_id=report["experiment_id"],
                screened_count=len(keys))


def issuer_worklist(full, progress):
    """Prioritize source review. No eligibility or valuation edits."""
    unavailable = dict(status="WAITING_FOR_MATCHED_GATE_REPORT", first20=[], queue=[])
    if (not full.get("estimate_vintage") or not full.get("asof_price_date")
            or any(full.get(k) != progress.get(k) for k in ("model","estimate_vintage","asof_price_date"))):
        return unavailable
    threshold = full["policy"]["Aplus_price_upside_pct"]
    rows = [r for r in full["all_market_research"] if r.get("rankable") is True
            and number(r["base"]["price_upside_pct"]) and r["base"]["price_upside_pct"] >= threshold]
    lookup = {(d["market"],d["code"]):d for d in progress["issuer_diagnostics"]}
    if (len(lookup) != len(progress["issuer_diagnostics"])
            or len({(r["market"],r["code"]) for r in rows}) != len(rows)
            or len(rows) != progress["high_upside_research_candidates"]):
        return unavailable
    queue = []
    for r in rows:
        diag = lookup.get((r["market"], r["code"]))
        if not diag or diag["financial_period"] != r["financial_period"]:
            return unavailable
        cert = r["certification"]
        pending = cert["gates_pending"]
        if (set(pending) != set(diag["still_pending_gates"])
                or set(cert["gates_passed"]) != set(diag["formally_passed_gates"])
                or set(cert["gates_failed"]) != set(diag["formally_failed_gates"])):
            return unavailable
        stages = diag["gate_stage"]
        if set(pending) - stages.keys():
            return unavailable
        priority = ["original_eight_quarter_statements","cash_and_working_capital",
                    "fully_diluted_shares","forecast_bridge","tradability"]
        needs = sorted(pending, key=lambda k:priority.index(k) if k in priority else len(priority))
        blocked = bool(r.get("recommendation_blocked") or cert["gates_failed"])
        sell = bool((r.get("insider_sell_overlay") or {}).get("needs_manual_review"))
        queue.append(dict(code=r["code"], name=r["name"], market=r["market"],
                          blocked=blocked, insider_review=sell, pending=needs,
                          failed=cert["gates_failed"], passed_count=len(cert["gates_passed"]),
                          sources_captured=sum(stages[k]["stage"]=="SOURCE_CAPTURED" for k in needs),
                          upside_pct=r["base"]["price_upside_pct"],
                          next_gate=needs[0] if needs else None,
                          next_action=stages[needs[0]]["reason"] if needs else None))
    queue.sort(key=lambda x:(x["blocked"], x["insider_review"], -x["passed_count"],
                             -x["sources_captured"], -x["upside_pct"], x["code"]))
    eligible = [x for x in queue if not x["blocked"] and x["pending"]]
    return dict(status="REVIEW_QUEUE_ONLY", estimate_vintage=full["estimate_vintage"],
                asof_price_date=full["asof_price_date"], price_threshold_pct=threshold,
                candidate_count=len(queue), queue=queue, first20=[x["code"] for x in eligible[:20]],
                first20_checks=[dict(code=x["code"],checks=[
                    dict(gate=k,stage=v["stage"],reason=v["reason"],required=v["required_evidence"])
                    for k,v in lookup[(x["market"],x["code"])]["gate_stage"].items()
                    if k in x["pending"]]) for x in eligible[:20]])


def cash_review(report, review):
    """Reuse the exact fixed screen, without changing review order or certification."""
    work = review["issuer_worklist"]
    result = dict(status="WAITING_FOR_MATCHED_SCREEN", rows=[], formal_gates_added=0)
    if (review["research_only"].get("status") != "RESEARCH_ONLY"
            or work.get("status") != "REVIEW_QUEUE_ONLY"
            or any(not work.get(k) or report.get(k) != work[k]
                   for k in ("estimate_vintage", "asof_price_date"))):
        return result
    audit = report.get("lean_screen_audit") or []
    index = {(r["market"],r["code"]):r for r in audit}
    if not index or len(index)!=len(audit):
        return result
    if __package__:
        from .lean_value_inputs import MIN_CASH_CONVERSION
    else:
        from lean_value_inputs import MIN_CASH_CONVERSION
    for row in work["queue"]:
        source = index.get((row["market"],row["code"])) or {}
        facts = source.get("lean_facts") or {}
        ocf, net, ratio = (facts.get(k) for k in ("ocf_ttm_k","net_income_ttm_k","ocf_to_net_income"))
        valid = (number(net) and net>0 and number(ocf) and number(ratio)
                 and math.isclose(ocf/net,ratio,rel_tol=1e-9,abs_tol=1e-12))
        state = ("MEETS" if ratio>=MIN_CASH_CONVERSION else "BELOW") if valid else "UNKNOWN"
        result["rows"].append(dict(code=row["code"],market=row["market"],name=row["name"],
            first20=row["code"] in work["first20"],state=state,
            ocf_ttm_k=ocf if number(ocf) else None,net_income_ttm_k=net if number(net) else None,
            ocf_to_net_income=ratio if valid else None,screen_exclusions=source.get("lean_exclusions")))
    result.update(status="CURRENT_AGGREGATES_ONLY",minimum_ratio=MIN_CASH_CONVERSION)
    for label, subset in (("all_candidates",result["rows"]),
                          ("first20",[r for r in result["rows"] if r["first20"]])):
        result[label]={s:sum(x["state"]==s for x in subset) for s in ("MEETS","BELOW","UNKNOWN")}
    return result


def run(root, provider_summary=None):
    if __package__:
        from .six_check_review import evaluate, markdown
    else:
        from six_check_review import evaluate, markdown
    root = Path(root)
    source = root / "rankings/latest_return_model_search.json"
    data = json.loads(source.read_text()) if source.exists() else {}
    report = build(data, provider_summary)
    report["input_parameter_count"] = data.get("parameter_count")
    report["input_horizons"] = [h.get("holding_sessions") for h in data.get("horizon_reports", [])]
    model = source.with_name("v880_full_results.json.gz")
    full = {}
    if model.exists():
        with gzip.open(model, "rt", encoding="utf-8") as stream:
            full = json.load(stream)
    report["research_only"] = research_lane(data, report, full)
    progress = source.with_name("v891_gate_progress.json")
    report["issuer_worklist"] = issuer_worklist(full, json.loads(progress.read_text()) if progress.exists() else {})
    report["issuer_worklist"]["cash_review"] = cash_review(data, report)
    report["issuer_backtest_status"] = full.get("backtest", {}).get("status")
    report["issuer_estimate_vintage"] = full.get("estimate_vintage")
    report["six_check_review"] = evaluate(data, full, report)
    report["issuer_worklist"]["active_review_codes"] = [x["code"] for x in report["six_check_review"]["rows"]]
    report["issuer_worklist"]["first20_reference_only"] = True
    if provider_summary is not None:
        return report  # Restricted provider aggregates remain local and unpublished.
    target = root / "rankings/annual_validation_review_latest.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(".tmp")
    temporary.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
    temporary.replace(target)
    page = target.with_name("six_check_review_latest.md")
    draft = page.with_suffix(".tmp")
    draft.write_text(markdown(report["six_check_review"]),encoding="utf-8")
    draft.replace(page)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-root", default="tw-market-data")
    parser.add_argument("--historical-summary", help="Local provider-produced aggregate; diagnostic only, never store licensed raw data")
    args = parser.parse_args()
    # A provider result is local-only unless separate redistribution rights have
    # been checked; do not automatically publish its derived aggregates.
    if args.historical_summary:
        source = Path(args.data_root) / "rankings/latest_return_model_search.json"
        report = run(args.data_root,json.loads(Path(args.historical_summary).read_text()))
    else:
        report = run(args.data_root)
    print(json.dumps({k:v for k,v in report.items() if k != "issuer_worklist"}, ensure_ascii=False, allow_nan=False))
