"""Separate archive coverage and 0050 scenarios. Never reconstruct past picks from late filings."""
import json
from pathlib import Path

from scripts.annual_validation_review import HISTORY
from scripts.five_year_sources import dependencies
from scripts.history_archive import verify_original
from scripts.tw_history_backfill import parse, historical_url
from scripts.tw_fundamentals import load
from scripts.lean_value_inputs import facts, MIN_CASH_CONVERSION

# Nominal NTD per unit on the ex-date, before any subsequent splits.
# https://www.twse.com.tw/zh/ETFortune/dividendList?stkNo=0050
# https://www.twse.com.tw/staticFiles/news/news/tsecnews/8a8216d696b406fc0196ce27c2e90063.pdf
CASH = {"2024-01-17":3., "2024-07-16":1., "2025-01-17":2.7,
        "2025-07-21":.36, "2026-01-22":1., "2026-07-21":.6}
SPLITS = {"2025-06-18":4}


def coverage(root, year):
    counts = {}
    for market in ("TWSE", "TPEX"):
        tables = []
        for kind in ("income", "cashflow"):
            for period in dependencies(year):
                path = root/"fundamentals"/period/f"{market}_{kind}.json"
                doc = load(path, period, market, kind)
                if not doc:
                    raise ValueError("INVALID_BATCH "+str(path))
                tables.append({r["code"]:r for r in doc["rows"]})
        common = set.intersection(*(set(t) for t in tables))
        complete = cash = growth = flagged = 0
        for code in common:
            records = [t[code] for t in tables]
            flagged += all(r.get("company_PIT_verified") is True for r in records)
            f = facts(*records, {}, None, None, 3)
            if any(f[k] is None for k in ("eps_ttm_indicative","operating_profit_ttm_k",
                                         "ocf_ttm_k","net_income_ttm_k")):
                continue
            complete += 1
            if f["ocf_to_net_income"] is None or f["ocf_to_net_income"] < MIN_CASH_CONVERSION:
                continue
            cash += 1
            growth += (f["eps_ttm_indicative"]>0 and f["operating_profit_ttm_k"]>0
                       and all(f[k] is not None and f[k]>=0 for k in
                               ("revenue_ytd_yoy_pct","operating_profit_ytd_yoy_pct","eps_ytd_yoy_pct")))
        counts[market] = dict(six_rows=len(common), ttm_complete=complete, cash_pass=cash,
                              financial_subset=growth, all_six_pit_flags=flagged)
    return counts


def quotes(folder, calendar, year):
    rows = []
    for month in range(1,13):
        key = f"{year}-{month:02}"
        ref = json.loads((folder/(key+".json")).read_text())
        if ref["identity"]!="0050-"+key or ref["source_url"]!=historical_url("0050",key):
            raise ValueError("WRONG_BENCHMARK")
        data = parse(verify_original(folder,ref),"0050",key)
        if [r["date"] for r in data]!=calendar[key]["days"]:
            raise ValueError("QUOTE_DATES_MISMATCH "+key)
        rows.extend(data)
    return rows


def scenario(rows, policy, multiplier):
    # Match execution.py cost arithmetic without asserting fillability.
    first, last = rows[1], rows[-1]
    costs = policy["costs"]["etf"]
    size = policy["reference_capital_ntd"]
    def fee(value, side):
        return max(value*costs[side+"_fee_rate"],costs["minimum_fee_ntd"])*multiplier
    def friction(side):
        return multiplier*(costs[side+"_slippage_rate"]+costs["half_spread_rate"])
    paid = size+fee(size,"buy")
    units = size/(first["open"]*(1+friction("buy")))
    cash = dd = 0.
    peak = paid
    dates = [r["date"] for r in rows]
    if dates!=sorted(set(dates)) or any(d[:4]==dates[0][:4] and d not in dates[2:]
                                          for d in set(CASH)|set(SPLITS)):
        raise ValueError("ACTION_DATE_OR_ORDER")
    for r in rows[1:]:
        d = r["date"]
        units *= SPLITS.get(d,1)
        cash += units*CASH.get(d,0)
        gross = units*r["close"]*(1-friction("sell"))
        nav = gross*(1-costs["sell_tax_rate"])-fee(gross,"sell")+cash
        peak = max(nav,peak)
        dd = max(dd,1-nav/peak)
    if max(size/first["turnover_ntd"],units*last["close"]/last["turnover_ntd"])>policy["max_daily_participation"]:
        raise ValueError("TURNOVER_CAP")
    return dict(entry=first["date"],exit=last["date"],net_return=nav/paid-1,
                observed_close_drawdown=dd, fillability_verified=False)


def run(folder=Path("annual-source-audit"),root=Path("tw-market-data")):
    calendar = json.loads(Path("research/annual_session_candidates.json").read_text())
    policy = json.loads((root/"config/return_model_search_lean_v2.json").read_text())
    out = dict(model_returns=None, formal_Aplus_created=0, years={})
    for year in HISTORY:
        line = out["years"][year] = {}
        try:
            line["archive_only"] = coverage(root,year)
        except (OSError,ValueError,KeyError) as exc:
            line["financial_error"] = str(exc)
        try:
            rows = quotes(folder,calendar,year)
            line["benchmark_only"] = dict(sessions=len(rows),base=scenario(rows,policy,1),
                stress=scenario(rows,policy,policy["stress_cost_multiplier_excluding_tax"]))
        except (OSError,ValueError,KeyError) as exc:
            line["benchmark_error"] = str(exc)
    (folder/"diagnostics.json").write_text(json.dumps(out,indent=2,allow_nan=False)+"\n")
    return out


if __name__=="__main__":
    print(json.dumps(run(),allow_nan=False))
