"""Replay Dec 9 portfolios and reconcile archived *quotes*, never infer a fill.

Run python3 scripts/meta_alpha_dec14_source_replay.py in a checkout with
#211 and main 1464d40db5883c749d29cadeae4cf705ab426221 (or later) fetched.
Optional --input-dir holds the exact Git blobs named below and in
meta_alpha_dec10_capacity.BLOBS. The exchange payloads are gzip files.
"""
import argparse
import csv
import datetime as dt
import gzip
import hashlib
import io
import json
import subprocess
from collections import Counter
from decimal import Decimal
from pathlib import Path

from meta_alpha_dec10_capacity import BLOBS, read_blob, session, summarize
from meta_alpha_paired_csv_replay import replay


ARCHIVE = {
    "09-receipt.json": "6dcbd942d2052f6137c63eb711ead2ee36108811",
    "09-TPEX.gz": "3dd2df60f659f25317fde27e5968b861bea13e86",
    "10-early.json": "3b5c188a9ee3f1584383204476d900524fc887eb",
    "10-api-receipt.json": "afe3399e418a3c7f480c9ad91acf9cd8c695bcc4",
    "10-api-TWSE.gz": "68afd86bbb512756187ee922a6075a3239c325e9",
    "11-api-receipt.json": "4155eb2b79edbb651672b6829ab6bc093be4161c",
    "11-api-TWSE.gz": "cfcd2fbc3f2e0ad95d03d7ebbb1d2a64e80ffe5f",
    "10-receipt.json": "f2d4cecb36752e68c0a8f34fdbbf2d8825ddbb2e",
    "10-TWSE.gz": "eb9faaab67029784fc86baa4e6fcfc4874b058d3",
    "10-TPEX.gz": "378c1719f1cf718104373b5efd6a32cbfc13e2ec",
    "11-receipt.json": "6495cb03bb0629432b5e7a81d359394bb40dfb62",
    "11-TWSE.gz": "605b9a24a13a5095862aa32d7875e44d224ec86b",
    "11-TPEX.gz": "36df901eda218eb451f7081863be43bffe8a6aa7",
    "etf-receipt.json": "fd7b0b6192b7a96eb10b5b90b4bc375ff8a2c071",
    "etf.gz": "f083dd690bd71d0272f33a025cb08cc2b1b93ed5",
}
FIELDS = ("open", "close", "volume_shares", "turnover_ntd")
REGISTRATION = "84c913b1e817dd9fc1f302b98f769b19df28dc96"


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def archive(name, folder, receipt=None, *, return_bytes=False):
    oid = ARCHIVE[name]
    blob = (subprocess.check_output(["git", "cat-file", "blob", oid])
            if folder is None else (folder / name).read_bytes())
    header = f"blob {len(blob)}\0".encode()
    check(hashlib.sha1(header + blob).hexdigest() == oid, "Blob changed: " + name)
    if receipt is not None:
        blob = gzip.decompress(blob)
        digest = receipt.get("original_sha256") or receipt["original_response_sha256"]
        check(len(blob) == receipt["bytes"] and sha256(blob) == digest,
              "Original response mismatch: " + name)
    return blob if return_bytes else json.loads(blob)


def number(value):
    text = value.strip().replace(",", "")
    return None if text in ("", "--", "---") else Decimal(text)


def compare(values, row, columns=FIELDS):
    original = tuple(map(number, values))
    normalized = tuple(None if row[k] is None else Decimal(str(row[k])) for k in columns)
    return original, normalized


def verify_etf(folder):
    monthly = json.loads(read_blob("etf.json", folder))
    receipt = archive("etf-receipt.json", folder)
    linked = monthly["original_archive"].copy()
    linked.pop("receipt_path")
    check(receipt == linked and receipt["identity"] == "0050-2026-12", "ETF receipt")
    stock_day = archive("etf.gz", folder, receipt)
    rows = monthly["rows"]
    encoded = json.dumps(rows, sort_keys=True, separators=(",", ":")).encode()
    check(sha256(encoded) == receipt["parsed_rows_sha256"], "ETF row hash")
    check(stock_day["stat"] == "OK" and " 0050 " in stock_day["title"]
          and len(rows) == len(stock_day["data"]), "STOCK_DAY identity")
    for src, row in zip(stock_day["data"], rows):
        check(src[0] == "115/12/" + row["date"][-2:] and row["date"].startswith("2026-12-")
              and row["code"] == "0050" and row["market"] == "TWSE", "ETF row")
        a, b = compare(src[1:7], row, ("volume_shares", "turnover_ntd", "open",
                                      "high", "low", "close"))
        check(a == b, "ETF quote mismatch")
    return rows, receipt


def verify_market(day, folder, etf, universe):
    receipt = archive(day + "-receipt.json", folder)
    identity = receipt["identity"]
    date = "2026-12-" + day
    normalized = read_blob(day + ".json", folder)
    late = archive(day + "-api-receipt.json", folder)
    api = late["identity"]
    early = archive("10-early.json", folder, return_bytes=True) if day == "10" else normalized.encode()
    check(identity["date"] == api["date"] == date
          and sha256(early) == identity["normalized_sha256"]
          and sha256(normalized.encode()) == api["normalized_sha256"]
          and identity["raw_hashes"]["TPEX"] == api["raw_hashes"]["TPEX"], "Vintage mismatch")
    daily = session(day, etf, folder)
    early_rows = json.loads(early)
    earlier = {r["market"] + "/" + r["code"]: r for r in early_rows}
    check(len(earlier) == len(early_rows) and set(earlier) == set(daily), "Vintage coverage")
    meta = late["raw_archives"]["TWSE"]
    check(meta["original_sha256"] == api["raw_hashes"]["TWSE"], "Unlinked TWSE API")
    late_quotes = {}
    for raw in archive(day + "-api-TWSE.gz", folder, meta):
        key = "TWSE/" + raw["Code"]
        if key in daily:
            check(key not in late_quotes and raw["Date"] == "11512" + day, "TWSE key " + key)
            late_quotes[key] = [raw[k] for k in ("OpeningPrice", "ClosingPrice", "TradeVolume", "TradeValue")]
    payload = {}
    for market in ("TWSE", "TPEX"):
        meta = receipt["raw_archives"][market]
        check(meta["original_sha256"] == identity["raw_hashes"][market], "Unlinked receipt")
        payload[market] = archive(day + "-" + market + ".gz", folder, meta)
    tw = payload["TWSE"]
    check(tw["stat"] == "OK" and tw["date"] == date.replace("-", ""), "TWSE date")
    table, = [t for t in tw["tables"] if "證券代號" in t.get("fields", [])
              and "開盤價" in t["fields"] and "成交股數" in t["fields"]]
    fields = [table["fields"].index(k) for k in ("證券代號", "開盤價", "收盤價", "成交股數", "成交金額")]
    source = {}
    for raw in table["data"]:
        code, *values = [raw[i] for i in fields]
        key = "TWSE/" + code
        if key in daily:
            check(key not in source, "Duplicate " + key)
            source[key] = values
    for raw in payload["TPEX"]:
        key = "TPEX/" + raw["SecuritiesCompanyCode"]
        if key in daily:
            check(key not in source and raw["Date"] == "11512" + day, "TPEx key " + key)
            source[key] = [raw[k] for k in ("Open", "Close", "TradingShares", "TransactionAmount")]
    check(set(source) == set(daily) and universe <= set(daily), "Quote coverage")
    differences = []
    for key, row in daily.items():
        a, original_row = compare(source[key], earlier[key])
        api_row, b = compare(late_quotes[key] if row["market"] == "TWSE" else source[key], row)
        check(a == original_row and api_row == b, "Raw/normalized mismatch " + key)
        if a != b:
            # Never equate missing data and zero or drop a registered member.
            check((day, key) == ("10", "TWSE/1470") and key not in universe
                  and a == (None, None, 0, 0) and b == (None,) * 4, "Mismatch " + key)
            differences.append({"id": key, "outside_registered_cohorts": True,
                                "MI_INDEX_volume_turnover": [0, 0],
                                "STOCK_DAY_ALL_volume_turnover": [None, None]})
    return daily, dict(captured_at=receipt["captured_at"], sources=identity["sources"],
                       api_captured_at=late["captured_at"], api_twse=api["sources"]["TWSE"],
                       api_twse_sha256=api["raw_hashes"]["TWSE"],
                       rows_by_market=dict(Counter(r["market"] for r in daily.values())),
                       checked_registered_instruments=len(universe),
                       raw_sha256=identity["raw_hashes"], differences=differences)


def tpex_opening_limits(folder, first, universe):
    """Use the prior session's published bands, never infer queue priority."""
    rec = archive("09-receipt.json", folder)
    meta = rec["raw_archives"]["TPEX"]
    stamp = dt.datetime.fromisoformat(rec["captured_at"])
    check(rec["identity"]["date"] == "2026-12-09" and stamp.tzinfo is not None
          and stamp < dt.datetime.fromisoformat("2026-12-10T09:00:00+08:00")
          and meta["original_sha256"] == rec["identity"]["raw_hashes"]["TPEX"],
          "Missing pre-entry limits")
    expected = {k for k in universe if k.startswith("TPEX/")}
    seen, limits, missing = set(), {}, []
    for row in archive("09-TPEX.gz", folder, meta):
        key = "TPEX/" + row["SecuritiesCompanyCode"]
        if key not in expected:
            continue
        check(key not in seen and row["Date"] == "1151209", "Limit key " + key)
        seen.add(key)
        low, high = number(row["NextLimitDown"]), number(row["NextLimitUp"])
        check(low is not None and high is not None and 0 < low < high, "Invalid band " + key)
        quote = first[key]["open"]
        if quote is None:
            missing.append(key)
            continue
        price = Decimal(str(quote))
        check(low <= price <= high, "Price outside prior band " + key)
        if price in (low, high):
            limits[key] = dict(side="upper" if price == high else "lower", open=quote)
    check(seen == expected, "Incomplete TPEx limit coverage")
    return dict(source_captured_at=rec["captured_at"], source_sha256=meta["original_sha256"],
                examined=len(seen)-len(missing), missing_open=sorted(missing),
                open_at_limit=limits, twse_checked=False, queue_position_verified=False)


def report(folder):
    reg = json.loads(read_blob("registration.json", folder))
    p = reg["portfolios"]
    rows = list(csv.DictReader(io.StringIO(read_blob("pool.csv", folder))))
    ids = [r["market"] + "/" + r["code"] for r in rows if r["status"] == "ok"]
    symbols = {k.split("/")[1]: k for k in ids}
    matched = p["matched_equal_weight"]
    check(len(symbols) == len(ids) == matched["count"] == 1471
          and matched["blob"] == BLOBS["pool.csv"] and p["etf"] == ["TWSE/0050"]
          and reg["signal_local_date"] == "2026-12-09", "Frozen pool")
    names = ("value_quality", "value_quality_momentum")
    ranks = replay(rows)
    check(len(ranks) == 2, "Missing ranking")
    for name, rank in zip(names, ranks):
        check(len(rank) == 20 and [symbols[x] for x in rank] == p[name], "Rank changed: " + name)
    overlap = set(p[names[0]]) & set(p[names[1]])
    check(len(overlap) == reg["eligible_overlap"], "Pair overlap")
    universe = set(ids) | set(p["etf"])
    etf, etf_receipt = verify_etf(folder)
    first, entry = verify_market("10", folder, etf, universe)
    last, mark = verify_market("11", folder, etf, universe)
    results = {}
    for name, members in p.items():
        keys = ids if name == "matched_equal_weight" else members
        summary = summarize(keys, first, last, reg["portfolio_reference_ntd"])
        results[name] = {k: summary[k] for k in ("n", "quote_pairs", "provably_below_target_count",
                                                "minimum_residual_cash_ntd", "unassessed_capacity_count")}
        results[name].update(missing_entry_open=sorted(k for k in keys if first[k]["open"] is None),
                             missing_mark_close=sorted(k for k in keys if last[k]["close"] is None),
                             verified_auction_shares=None, actual_fills=None, actual_cash=None,
                             net_nav=None, net_total_return=None, excess_return=None)
    # Manual public TWSE TWT49U cross-check. This single row is not
    # comprehensive action coverage or evidence of any shares held.
    check("TWSE/6994" in ids and all("TWSE/6994" not in p[k] for k in names)
          and first["TWSE/6994"]["close"] == 15.65, "Ex-date check")
    event = dict(id="TWSE/6994", cohort="matched_equal_weight", ex_date="2026-12-11",
                 prior_close=15.65, gross_dividend_ntd_per_share="0.606700",
                 source="https://www.twse.com.tw/rwd/zh/exRight/TWT49U?"
                        "endDate=20261211&response=html&startDate=20261211",
                 manual_lookup=True, entitlement_shares=None, cash_receivable=None)
    return dict(status="ARCHIVED_QUOTES_ONLY", registration=REGISTRATION,
                portfolio_reference_ntd=reg["portfolio_reference_ntd"],
                tpex_opening_band_check=tpex_opening_limits(folder, first, universe),
                single_action_cross_check=event,
                ordered_top20_matches=list(names), overlap=len(overlap), fields=FIELDS,
                etf_original_sha256=etf_receipt["original_response_sha256"],
                etf_captured_at=etf_receipt["captured_at_utc"], etf_rows_checked=len(etf),
                etf_source=etf_receipt["source_url"], entry_20261210=entry, mark_20261211=mark,
                cohorts=results, corporate_actions_complete=False, certification=False,
                interpretation="Opening auction volume, eligibility, queues and actions unverified. "
                "Daily volume only bounds capacity. Cash floors are lower bounds, not balances. "
                "Missing opens do not roll forward. No result at 21/63 sessions or 12 months.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", type=Path)
    print(json.dumps(report(parser.parse_args().input_dir), ensure_ascii=False,
                     indent=2, allow_nan=False))
