"""Replay the Dec 9 registration's first two sessions using pinned git blobs.

Run from a checkout containing the registration and quote commits. Daily volume
is only an upper bound on the opening cross. No execution is imputed.
"""
import argparse
import csv
import hashlib
import io
import json
import math
import subprocess
from pathlib import Path
from statistics import mean, median


BLOBS = {
    "registration.json": "bf45dfd3e53754d7f65f5bddc0386642b922164e",
    "pool.csv": "e0a63a8cb74a06e2759033d2f2f50d9677319ece",
    "10.json": "cb2f8aadffae6ee56ebd3cb15a3014a1b07979ca",
    "11.json": "5112c1369907034d0b17cc4a4e5cff52d316bb86",
    "etf.json": "78ab23d6950cd8140006aafe70ecd3c4ccbe8741",
}


def read_blob(name, folder):
    digest = BLOBS[name]
    if folder is None:
        raw = subprocess.check_output(["git", "cat-file", "blob", digest])
    else:
        raw = (folder / name).read_bytes()
    header = f"blob {len(raw)}".encode() + bytes([0])
    if hashlib.sha1(header + raw).hexdigest() != digest:
        raise ValueError(f"Input changed: {name}")
    return raw.decode("utf-8")


def session(day, etf, folder):
    date = f"2026-12-{day}"
    rows = json.loads(read_blob(day + ".json", folder))
    indexed = {}
    for row in rows:
        symbol = row["market"] + "/" + row["code"]
        if row["date"] != date or symbol in indexed:
            raise ValueError(f"Session or duplicate error: {symbol}")
        indexed[symbol] = row
    benchmark, = [row for row in etf if row["date"] == date]
    if any(indexed["TWSE/0050"][field] != benchmark[field]
           for field in ("open", "close", "volume_shares", "market", "code")):
        raise ValueError("0050 benchmark and daily file disagree")
    return indexed


def capacity_floor(bar, budget):
    # Opening shares <= daily shares, thus budget - maximum spend is a
    # conservative cash floor. If the daily observation is absent, count
    # no proven shortfall. Do not treat an unknown execution as a cash fill.
    quote = bar.get("open")
    volume = bar.get("volume_shares")
    if not quote or quote <= 0 or volume is None or volume < 0:
        return None
    max_notional = volume * 0.01 * quote * 1.001
    fee = max(20, max_notional * 0.00035625) if max_notional else 0
    return max(0, budget - max_notional - fee)


def summarize(symbols, first, last, capital):
    budget = capital / len(symbols)
    prices = {}
    floors = {}
    unavailable = []
    for symbol in symbols:
        bar = first.get(symbol, {})
        opening = bar.get("open")
        closing = last.get(symbol, {}).get("close")
        if opening and opening > 0 and closing and closing > 0:
            prices[symbol] = closing / opening - 1
        floor = capacity_floor(bar, budget)
        if floor is None:
            unavailable.append(symbol)
        elif floor > 0:
            floors[symbol] = math.floor(floor * 100) / 100
    cash = math.floor(math.fsum(floors.values()) * 100) / 100
    complete = len(prices) == len(symbols)
    return {
        "n": len(symbols),
        "quote_pairs": len(prices),
        "missing_pairs": sorted(set(symbols) - prices.keys()),
        "raw_equal_weight_change": mean(prices.values()) if complete else None,
        "matched_only_raw_change": mean(prices.values()) if prices else None,
        "negative_pairs": sum(v < 0 for v in prices.values()),
        "budget_per_security_ntd": budget,
        "provably_below_target_count": len(floors),
        "unassessed_capacity_count": len(unavailable),
        "minimum_residual_cash_ntd": cash,
        "minimum_residual_cash_fraction": cash / capital,
        "cash_floors_ntd": floors,
        "net_total_return": None,
    }


HISTORY_COMMIT = "9b49a3b98f2b95aae79b4735b5cdde6f95c426ba"
HISTORY_DATES = (
    "2026-11-11 2026-11-12 2026-11-13 2026-11-16 2026-11-17 2026-11-18 "
    "2026-11-19 2026-11-20 2026-11-23 2026-11-24 2026-11-25 2026-11-26 "
    "2026-11-27 2026-11-30 2026-12-01 2026-12-02 2026-12-03 2026-12-04 "
    "2026-12-07 2026-12-08"
).split()


def prior_turnover(symbols, folder):
    values = {key: [] for key in symbols}
    for day in HISTORY_DATES:
        path = f"tw-market-data/prices/{day}.json"
        if folder is None:
            raw = subprocess.check_output(["git", "show", f"{HISTORY_COMMIT}:{path}"])
        else:
            raw = (folder / (day + ".json")).read_bytes()
        seen = set()
        for row in json.loads(raw):
            key = row["market"] + "/" + row["code"]
            if key not in values:
                continue
            amount = row.get("turnover_ntd")
            if (key in seen or row["date"] != day or amount is None
                    or not math.isfinite(amount) or amount < 0):
                raise ValueError(f"Invalid turnover for {key} on {day}")
            seen.add(key)
            values[key].append(amount)
        if seen != symbols:
            raise ValueError(f"Missing historical legs on {day}")
    return {key: median(series) for key, series in values.items()}


def report(folder=None):
    reg = json.loads(read_blob("registration.json", folder))
    config = reg["portfolios"]
    capital = reg["portfolio_reference_ntd"]
    columns = csv.DictReader(io.StringIO(read_blob("pool.csv", folder)))
    pool = [r["market"] + "/" + r["code"] for r in columns if r["status"] == "ok"]
    value = config["value_quality"]
    momentum = config["value_quality_momentum"]
    common = set(value) & set(momentum)
    if (len(pool) != len(set(pool)) or len(pool) != config["matched_equal_weight"]["count"]
            or len(common) != reg["eligible_overlap"] or len(set(value)) != 20
            or len(set(momentum)) != 20 or not set(value + momentum).issubset(pool)):
        raise ValueError("Frozen portfolios do not reconcile")
    etf = json.loads(read_blob("etf.json", folder))["rows"]
    first = session("10", etf, folder)
    last = session("11", etf, folder)
    cohorts = {"value_quality": value, "value_quality_momentum": momentum,
               "matched_equal_weight": pool, "etf": config["etf"]}
    totals = {label: summarize(keys, first, last, capital) for label, keys in cohorts.items()}
    subsets = {"common": common, "added": set(momentum) - common, "removed": set(value) - common}
    turnover = prior_turnover(set(value + momentum), folder)
    threshold = capital / 20 / 0.01
    for name in ("value_quality", "value_quality_momentum"):
        flags = {k for k in cohorts[name] if turnover[k] < threshold}
        shortfalls = set(totals[name]["cash_floors_ntd"])
        totals[name]["prior_liquidity_warning"] = {
            "flagged": sorted(flags),
            "flagged_and_proven_short": len(flags & shortfalls),
            "short_without_warning": sorted(shortfalls - flags),
        }
    changes = {}
    legs = {}
    for label, keys in subsets.items():
        for symbol in sorted(keys):
            start = first[symbol]["open"]
            end = last[symbol]["close"]
            legs[symbol] = {"basket": label, "open": start, "close": end,
                            "daily_shares": first[symbol]["volume_shares"],
                            "prior_median_turnover_ntd": turnover[symbol],
                            "change": end / start - 1}
        changes[label] = mean(legs[k]["change"] for k in sorted(keys))
    gap = totals["value_quality_momentum"]["raw_equal_weight_change"] - totals["value_quality"]["raw_equal_weight_change"]
    if not math.isclose(gap, (changes["added"] - changes["removed"]) * len(subsets["added"]) / 20, abs_tol=1e-12):
        raise ValueError("Replacement contribution mismatch")
    return {
        "as_of": "2026-12-11 close, from 2026-12-10 open",
        "source_blobs": BLOBS,
        "history_commit": HISTORY_COMMIT,
        "history_dates": HISTORY_DATES,
        "prior_turnover_threshold_ntd": threshold,
        "prior_liquidity_test": "Retrospective screen designed after observing the shortfalls. Prior median daily turnover below target divided by 1% is a warning, not a capacity guarantee or an original signal.",
        "registration_commit": "84c913b1e817dd9fc1f302b98f769b19df28dc96",
        "quote_commit": "9573e6c835ecfd855d28fda0f4d06fa737a3561a",
        "interpretation": "Raw unadjusted quote changes only. Daily volume bounds opening capacity from above. Cash floors include buy fees and slippage, no redistribution. Missing pairs are never assigned zero returns. Auction volumes, queue and complete corporate actions remain unverified.",
        "cohorts": totals,
        "raw_subsets": changes,
        "momentum_minus_value_raw": gap,
        "top20_union": legs,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", type=Path, help="Optional local copies named by BLOBS")
    print(json.dumps(report(parser.parse_args().input_dir), ensure_ascii=False, indent=2, allow_nan=False))
