#!/usr/bin/env python3
"""Progressive official MOPS insider market-trade collection; never invent missing months.

IRB110 is a monthly issuer/share master, NOT a market-trade feed.
query6_1 is the monthly post-trade disclosure. A prior-transfer notice,
holdings delta, pledge, gift or RSU is never counted as a market buy.
"""
import argparse
import csv
import datetime as dt
import gzip
import hashlib
import html
import json
import os
import re
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "tw-market-data" / "insider"
TW = dt.timezone(dt.timedelta(hours=8))
IRB_HOST = "https://siis.twse.com.tw"
MOPS_URL = "https://mops.twse.com.tw/mops/api/query6_1"
MARKETS = {"TWSE": "sii", "TPEX": "otc"}
# Publicly identified 2026 buyer leads are first in the verification queue,
# NOT accepted as official purchases until each MOPS original is hash-verified.
# The remaining listed/OTC universe is always scanned after these leads.
PRIORITY_REVIEW_CODES = (
    "9802", "2520", "6116", "4919", "3705",
    "6176", "2106", "6869", "9938", "3040",
    # 3189 is a public selling lead; priority for MOPS verification ONLY.
    # Neither the screenshot nor this queue entry proves actual market selling.
    "3189",
    # 2026 footwear supply-chain market-buyer leads: candidates only.
    # MOPS market-trade fields, original SHA256 and holder dedup must pass
    # before ANY company is counted as a verified buyer.
    "9910", "6965", "6768", "4766",
    # Peer controls: no positive-buy inference from third-party zero/absence.
    "9904", "6890", "8404", "1307", "8935", "4426", "3679",
)
# Dedicated sector override: footwear production and directly linked materials.
# Do not equate inclusion with an observed trade or a zero-purchase finding.
FOOTWEAR_SUPPLY_CHAIN_CODES = (
    "9802", "9938", "9910", "6965", "6768", "4766",
    "9904", "6890", "8404", "1307", "8935", "4426", "3679",
)
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; research-audit/1.0)",
           "Accept": "application/json,text/html;q=0.9"}
TR = re.compile(r"<tr\b[^>]*>(.*?)</tr>", re.I | re.S)
TD = re.compile(r"<td\b[^>]*>(.*?)</td>", re.I | re.S)
TAG = re.compile(r"<[^>]+>")

def atomic(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)

def put_json(path, obj):
    atomic(path, (json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode())

def get_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None

def number(v):
    if isinstance(v, bool):
        raise ValueError("INVALID_NUMBER")
    s = str(v).strip().replace(",", "")
    if s in ("", "-", "—"):
        return 0
    if not re.fullmatch(r"\d+(?:\.0+)?", s):
        raise ValueError("INVALID_NONNEGATIVE_SHARE_VALUE")
    return int(float(s))

def months_ending(day, count):
    # Data from the preceding month is due by the 15th; no premature month.
    year, month = day.year, day.month
    index = year * 12 + month - (3 if day.day <= 15 else 2)
    return [f"{(index - n)//12:04d}-{(index - n)%12+1:02d}"
            for n in range(count - 1, -1, -1)]

def months_year_to_date(day):
    """All reportable months since 2026-01, including future years.

    Retain the legacy function name for compatibility with existing jobs.
    Never reset to January of the next year.
    """
    latest = months_ending(day, 1)[0]
    year, month = (int(v) for v in latest.split("-"))
    start_index = 2026 * 12
    last_index = year * 12 + month - 1
    return [f"{i//12:04d}-{i%12+1:02d}"
            for i in range(start_index, last_index + 1)]


def parse_irb110(raw):
    doc = raw.decode("big5", errors="replace")
    rows = {}
    for part in TR.findall(doc):
        fields = [html.unescape(TAG.sub("", x)).replace("\u3000", "").strip()
                  for x in TD.findall(part)]
        if len(fields) < 8:
            continue
        m = re.match(r"^(\d{4})(?!\d)", fields[0])
        if not m:
            continue
        code = m.group(1)
        issued = number(fields[1])
        if issued <= 0 or code in rows:
            raise ValueError("INVALID_OR_DUPLICATE_IRB_ISSUER")
        rows[code] = {"code": code, "issued_shares": issued}
    if len(rows) < 400:
        raise ValueError("IRB110_MISSING_MARKET_UNIVERSE")
    return rows

def parse_detail(raw):
    """Parse MOPS query6_1 holdings rollforward and actual exchange trades.

    API position 8/13 is centralized-market purchase/sale. Position 10/15
    covers private-placement increases/decreases, which affect the holdings
    bridge but are NOT market trades. Pledges never count as purchases.
    """
    doc = json.loads(raw.decode("utf-8-sig"))
    if doc.get("code") != 200 or not isinstance(doc.get("result"), dict):
        raise ValueError("MOPS_UNSUCCESSFUL_RESPONSE_NOT_ZERO")
    rawrows = doc["result"].get("data")
    if not isinstance(rawrows, list):
        raise ValueError("MOPS_DATA_MISSING_NOT_ZERO")
    holdings = {}
    parent_name = None
    for x in rawrows:
        if not isinstance(x, list) or len(x) < 19:
            raise ValueError("MOPS_UNKNOWN_SCHEMA")
        role, name, kind = [str(x[k] or "").strip() for k in (0, 1, 2)]
        # MOPS can use different whitespace for the same holder across roles.
        # Preserve word boundaries and require an identical holdings bridge.
        name = " ".join(name.split())
        # Verify all share-changing categories, including private placements.
        before, buy, other_in, private_in, sell, other_out, private_out, after = (
            number(x[k]) for k in (4, 8, 9, 10, 13, 14, 15, 18))
        if abs(before + buy + other_in + private_in
               - sell - other_out - private_out - after) > 1:
            raise ValueError("MOPS_HOLDINGS_ROLLFORWARD_MISMATCH")

        family = ("配偶" in role or "未成年" in role)
        if family:
            # MOPS deliberately leaves family-holder name blank; associate
            # it with the nearest preceding named insider, not a new trade.
            if name:
                identity = name + "::SPOUSE_MINOR"
            elif parent_name:
                identity = parent_name + "::SPOUSE_MINOR"
            elif any((before, buy, other_in, private_in, sell,
                      other_out, private_out, after)):
                raise ValueError("MOPS_ORPHAN_FAMILY_HOLDER_NEEDS_REVIEW")
            else:
                continue
        elif role and name:
            parent_name = name
            identity = name
        elif any((before, buy, other_in, private_in, sell,
                  other_out, private_out, after)):
            raise ValueError("MOPS_UNIDENTIFIED_ROW_WITH_SHARES_REQUIRES_REVIEW")
        else:
            continue

        # One account can appear under multiple director, executive, legal
        # representative and major-shareholder roles. Never sum duplicates.
        # Conflicting names/amounts remain review-required, not guessed.
        key = (identity, kind)
        values = (before, buy, other_in, private_in,
                  sell, other_out, private_out, after)
        if key in holdings and holdings[key] != values:
            raise ValueError("MOPS_SAME_NAME_ACCOUNT_COLLISION_NEEDS_REVIEW")
        holdings[key] = values
    if rawrows and not holdings:
        raise ValueError("MOPS_NO_VALID_HOLDER_ROWS")
    return {"buy_shares": sum(x[1] for x in holdings.values()),
            "sell_shares": sum(x[4] for x in holdings.values()),
            "other_in_shares": sum(x[2] + x[3] for x in holdings.values()),
            "other_out_shares": sum(x[5] + x[6] for x in holdings.values()),
            "unique_display_keys": len(holdings),
            "dedup_method": "NAME_AND_ACCOUNT_TYPE_EXACT_HOLDINGS_CONSERVATIVE_NOT_FORMAL",
            "original_holder_account_identity_certified": False}

def fetch(url, payload=None, timeout=25):
    hdr = dict(HEADERS)
    if payload is not None:
        hdr["Content-Type"] = "application/json"
        hdr["Origin"] = "https://mops.twse.com.tw"
        hdr["Referer"] = "https://mops.twse.com.tw/"
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8") if payload is not None else None,
        headers=hdr, method="POST" if payload is not None else "GET")
    with urllib.request.urlopen(req, timeout=timeout) as response:
        if response.status != 200:
            raise ValueError("NON_200_RESPONSE")
        return response.read(6_000_001)

def save_original(path, raw, url, asof, previous=None):
    if not (20 <= len(raw) <= 6_000_000):
        raise ValueError("ORIGINAL_BYTES_EMPTY_OR_OVERSIZED")
    digest = hashlib.sha256(raw).hexdigest()
    archive = path.parent / (path.stem + "_" + digest + ".gz")
    if archive.exists():
        # A valid digest-named archive is immutable. Preserve a damaged copy
        # before repairing from freshly verified official response bytes.
        saved_bytes = archive.read_bytes()
        try:
            recovered = gzip.decompress(saved_bytes)
        except (OSError, EOFError):
            recovered = b""
        if hashlib.sha256(recovered).hexdigest() != digest:
            bad_suffix = hashlib.sha256(saved_bytes).hexdigest()[:16]
            evidence_path = archive.with_name(archive.name + "." + bad_suffix + ".corrupt")
            if not evidence_path.exists():
                atomic(evidence_path, saved_bytes)
            atomic(archive, gzip.compress(raw, mtime=0))
    else:
        atomic(archive, gzip.compress(raw, mtime=0))
    now = dt.datetime.now(dt.timezone.utc).isoformat()
    rec = {"url": url, "source_date": asof, "sha256": digest,
           "raw_archive": archive.name, "fetched_at": now,
           "first_captured_at": (previous or {}).get("first_captured_at", now),
           "formal_PIT_verified": False}
    put_json(path, rec)
    return rec

def capture_irb(base, months, refresh_latest=2, getter=fetch):
    failures = []
    for month in months:
        year, m = month.split("-")
        for market, route in MARKETS.items():
            receipt = base / "irb110" / month / (market + ".json")
            existing = get_json(receipt)
            archive = receipt.parent / existing.get("raw_archive", "") if existing else None
            if existing and archive.is_file() and month not in months[-refresh_latest:]:
                continue
            url = f"{IRB_HOST}/publish/{route}/{int(year)-1911}IRB110_{m}.HTM"
            try:
                raw = getter(url)
                parse_irb110(raw)
                save_original(receipt, raw, url, month, existing)
            except (OSError, ValueError, TypeError, KeyError, urllib.error.HTTPError) as ex:
                failures.append({"month": month, "market": market, "reason": str(ex)[:250]})
    return failures

def irb_master(base, month):
    out = {}
    for market in MARKETS:
        rec = get_json(base / "irb110" / month / (market + ".json"))
        if not rec:
            return {}
        archive = base / "irb110" / month / rec["raw_archive"]
        try:
            raw = gzip.decompress(archive.read_bytes())
            if hashlib.sha256(raw).hexdigest() != rec["sha256"]:
                return {}
            rows = parse_irb110(raw)
        except (OSError, ValueError, KeyError):
            return {}
        for code, data in rows.items():
            if code in out:
                raise ValueError("CROSS_MARKET_DUPLICATE_CODE")
            out[code] = dict(data, market=market)
    return out

def verified_detail_receipt(base, month, code, row):
    """Only a source-hashed, schema-valid and numerically consistent filing is cached."""
    if not row or row.get("code") != code or row.get("month") != month:
        return False
    try:
        archive = base / "detail" / month / row["raw_archive"]
        raw = gzip.decompress(archive.read_bytes())
        if hashlib.sha256(raw).hexdigest() != row["sha256"]:
            return False
        parsed = parse_detail(raw)
        return all(row.get(key) == parsed[key] for key in
                   ("buy_shares", "sell_shares"))
    except (OSError, EOFError, ValueError, KeyError, TypeError, json.JSONDecodeError):
        return False


def recover_failed_original(base, month, code, market):
    """Reparse a previously archived failed response without any HTTP request.

    A failed payload becomes an accepted filing only if its SHA256, response
    schema and every holder's holdings bridge pass the current parser.
    """
    failed = base / "failed" / month / (code + ".json")
    saved = get_json(failed)
    if not saved:
        return False
    try:
        archive = failed.parent / saved["raw_archive"]
        raw = gzip.decompress(archive.read_bytes())
        if hashlib.sha256(raw).hexdigest() != saved["sha256"]:
            return False
        parsed = parse_detail(raw)
        record = base / "detail" / month / (code + ".json")
        receipt = save_original(record, raw, MOPS_URL, month)
        put_json(record, dict(receipt, **parsed, code=code, month=month,
                              market=market,
                              status="OFFICIAL_ARCHIVED_RESPONSE_REPARSED_DEDUP_UNVERIFIED"))
        return True
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
        return False

def deferred_identity_conflict(base, month, code, last_error, now=None):
    """Cache unresolved duplicate-identity official records without pretending they are verified.

    Always reparse the SHA-checked failed original before deferring; parser fixes
    will take effect immediately. Retry the official source after seven days.
    """
    if not last_error or last_error.get("reason") != "MOPS_SAME_NAME_ACCOUNT_COLLISION_NEEDS_REVIEW":
        return False
    try:
        now = now or dt.datetime.now(dt.timezone.utc)
        last = dt.datetime.fromisoformat(last_error["last_attempted_at"])
        if now - last >= dt.timedelta(days=7):
            return False
        rec = get_json(base / "failed" / month / (code + ".json"))
        if not rec:
            return False
        raw = gzip.decompress((base / "failed" / month / rec["raw_archive"]).read_bytes())
        if hashlib.sha256(raw).hexdigest() != rec["sha256"]:
            return False
        try:
            parse_detail(raw)
        except ValueError as exc:
            return str(exc) == "MOPS_SAME_NAME_ACCOUNT_COLLISION_NEEDS_REVIEW"
        return False
    except (OSError, EOFError, ValueError, KeyError, TypeError):
        return False


def source_failure(exc):
    """An identity conflict is not a source outage."""
    return (isinstance(exc, (OSError, json.JSONDecodeError))
            or str(exc) in ("MOPS_UNSUCCESSFUL_RESPONSE_NOT_ZERO",
                             "MOPS_DATA_MISSING_NOT_ZERO",
                             "NON_200_RESPONSE"))


def capture_details(base, months, master, limit, gap=2.0, getter=fetch, deadline=None):
    requested, succeeded, errors = 0, 0, []
    consecutive_source_failures = deferred_reviews = 0
    # Accelerate official verification of public 2026 buyer leads, then scan
    # EVERY remaining listed/OTC issuer. Prioritization never proves a buy.
    # Fill each priority issuer's entire Jan-2026-onward window first;
    # broad market discovery remains most-recent-month-first after that.
    def pairs():
        for code in PRIORITY_REVIEW_CODES:
            if code in master:
                for month in reversed(months):
                    yield month, code
        other_codes = [code for code in sorted(master)
                       if code not in PRIORITY_REVIEW_CODES]
        for month in reversed(months):
            for code in other_codes:
                yield month, code

    for month, code in pairs():
            record = base / "detail" / month / (code + ".json")
            prior = get_json(record)
            if verified_detail_receipt(base, month, code, prior):
                continue
            if recover_failed_original(base, month, code, master[code]["market"]):

                succeeded += 1
                continue
            retry = base / "retry" / month / (code + ".json")
            last_error = get_json(retry)
            if deferred_identity_conflict(base, month, code, last_error):
                deferred_reviews += 1
                continue
            # An invalid cached detail pointer is not a verified filing. Respect
            # the latest retry cooldown even if such a stale pointer exists,
            # otherwise scheduled scans repeatedly spend MOPS requests on the
            # same failing issuer-month before its backoff expires.
            if last_error and last_error.get("last_attempted_at"):
                try:
                    elapsed = dt.datetime.now(dt.timezone.utc) - dt.datetime.fromisoformat(last_error["last_attempted_at"])
                    if elapsed.total_seconds() < 24 * 3600:
                        continue
                except (ValueError, TypeError):
                    pass
            if requested >= limit:
                return {"requested": requested, "succeeded": succeeded, "errors": errors,
                        "deferred_identity_conflicts": deferred_reviews}
            # Leave 30s for a final MOPS request, and further workflow time
            # for rebuilding the audited report and pushing source receipts.
            if deadline is not None and time.monotonic() + 30 >= deadline:
                return {"requested": requested, "succeeded": succeeded, "errors": errors,
                        "deferred_identity_conflicts": deferred_reviews,
                        "stopped": "TIME_BUDGET_GRACEFUL_PARTIAL_COMMIT"}
            requested += 1
            y, m = month.split("-")
            payload = {"companyId": code, "dataType": "2", "subsidiaryCompanyId": "",
                       "year": str(int(y) - 1911), "month": m}
            raw = None
            try:
                raw = getter(MOPS_URL, payload)
                parsed = parse_detail(raw)
                receipt = save_original(record, raw, MOPS_URL, month)
                put_json(record, dict(receipt, **parsed, code=code, month=month,
                                      market=master[code]["market"],
                                      status="OFFICIAL_MOPS_CAPTURED_HOLDER_DEDUP_UNVERIFIED"))
                succeeded += 1
                consecutive_source_failures = 0
            except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError) as ex:
                err = {"code": code, "month": month, "reason": str(ex)[:250]}
                errors.append(err)
                # Preserve parse-failure response bytes for a reproducible schema audit.
                # Never mark the company/month as a successful filing when parsing fails.
                if isinstance(raw, bytes) and raw:
                    try:
                        failed = base / "failed" / month / (code + ".json")
                        save_original(failed, raw, MOPS_URL, month, get_json(failed))
                    except (OSError, ValueError):
                        err["failed_payload_archive"] = "UNAVAILABLE"
                put_json(retry, dict(err, last_attempted_at=dt.datetime.now(dt.timezone.utc).isoformat()))
                if source_failure(ex):
                    consecutive_source_failures += 1
                else:
                    # The official endpoint returned a response; this is a
                    # row/identity review, not another consecutive outage.
                    # Keep the issuer-month pending without halting discovery.
                    consecutive_source_failures = 0
                if consecutive_source_failures >= 20:
                    return {"requested": requested, "succeeded": succeeded,
                            "errors": errors, "deferred_identity_conflicts": deferred_reviews,
                            "stopped": "SOURCE_OUTAGE_NO_ZERO_FILL"}
            if gap > 0:
                time.sleep(gap)
    return {"requested": requested, "succeeded": succeeded, "errors": errors,
            "deferred_identity_conflicts": deferred_reviews}

def build_ranking(base, months, master):
    complete, pending, positive_observed, negative_observed = [], [], [], []
    footwear_watchlist = []
    detail_ok = 0
    for code, item in sorted(master.items()):
        buy = sell = 0
        positive_months = negative_months = consecutive_net_sell_months = max_net_sell_streak = 0
        missing = []
        observed = []
        for month in months:
            row = get_json(base / "detail" / month / (code + ".json"))
            if not row or row.get("code") != code or row.get("month") != month:
                missing.append(month)
                consecutive_net_sell_months = 0
                continue
            rawpath = base / "detail" / month / row.get("raw_archive", "")
            try:
                original = gzip.decompress(rawpath.read_bytes())
                if hashlib.sha256(original).hexdigest() != row["sha256"]:
                    raise ValueError("BAD_SOURCE_HASH")
                parsed = parse_detail(original)
                if any(parsed[k] != row[k] for k in ("buy_shares", "sell_shares")):
                    raise ValueError("NORMALIZED_SOURCE_MISMATCH")
            except (OSError, ValueError, KeyError):
                missing.append(month)
                consecutive_net_sell_months = 0
                continue
            detail_ok += 1
            observed.append(month)
            buy += parsed["buy_shares"]
            sell += parsed["sell_shares"]
            if parsed["buy_shares"] > parsed["sell_shares"]:
                positive_months += 1
            if parsed["sell_shares"] > parsed["buy_shares"]:
                negative_months += 1
                consecutive_net_sell_months += 1
            else:
                consecutive_net_sell_months = 0
            max_net_sell_streak = max(max_net_sell_streak, consecutive_net_sell_months)
        if not item.get("issued_shares") or item["issued_shares"] <= 0:
            pending.append({"code": code, "missing_months": missing,
                            "reason": "INVALID_DENOMINATOR"})
            continue
        complete_months = len(observed) == len(months) and len(months) > 0
        if not complete_months:
            pending.append({"code": code, "missing_months": missing})
        if code in FOOTWEAR_SUPPLY_CHAIN_CODES:
            # Built ONLY from archive bytes that passed gzip, SHA256, parser
            # rollforward, and buy/sell numeric consistency checks above.
            # Unchecked months must never be inferred to contain zero buys.
            footwear_watchlist.append({
                "code": code, "market": item["market"],
                "buy_lots": round(buy / 1000, 3),
                "sell_lots": round(sell / 1000, 3),
                "net_lots": round((buy - sell) / 1000, 3),
                "buy_pct_of_issued": round(buy / item["issued_shares"] * 100, 5),
                "observed_months": observed,
                "missing_months": missing,
                "observed_month_count": len(observed),
                "expected_ytd_month_count": len(months),
                "positive_buy_observed": buy > 0,
                "status": ("HASHED_MOPS_BUY_OBSERVED_HOLDER_NOT_FORMALLY_CERTIFIED"
                           if buy > 0 else
                           "FULL_SCOPE_VERIFIED_NO_BUY" if complete_months else
                           "PARTIAL_SCOPE_NO_BUY_OBSERVED_NOT_ZERO"),
            })
        if not observed:
            continue
        shares = item["issued_shares"]
        entry = {"code": code, "market": item["market"], "issued_shares": shares,
                 "buy_lots": round(buy / 1000, 3), "sell_lots": round(sell / 1000, 3),
                 "net_lots": round((buy - sell) / 1000, 3),
                 "buy_pct_of_issued": round(buy / shares * 100, 5),
                 "sell_pct_of_issued": round(sell / shares * 100, 5),
                 "net_sell_pct_of_issued": round((sell - buy) / shares * 100, 5),
                 "net_pct_of_issued": round((buy - sell) / shares * 100, 5),
                 "positive_net_months": positive_months,
                 "negative_net_months": negative_months,
                 "max_consecutive_net_sell_months": max_net_sell_streak,
                 "latest_consecutive_net_sell_months": consecutive_net_sell_months,
                 "observed_month_count": len(observed),
                 "expected_ytd_month_count": len(months),
                 "observed_months": observed,
                 "missing_months": missing,
                 "year_to_date_complete": complete_months,
                 "buy_amount_is_observed_months_only": not complete_months,
                 "sell_amount_is_observed_months_only": not complete_months}
        if complete_months:
            complete.append(entry)
        # The user wants ONLY stocks with recorded actual market purchases.
        # An incomplete issuer can appear provisionally with coverage disclosed.
        if buy > 0:
            positive_observed.append(entry)
        if sell > 0:
            negative_observed.append(entry)
    sort_by_purchase = lambda x: (-x["buy_pct_of_issued"], -x["net_pct_of_issued"], x["code"])
    complete.sort(key=sort_by_purchase)
    positive_observed.sort(key=sort_by_purchase)
    negative_observed.sort(key=lambda x: (-x['sell_pct_of_issued'], -x['net_sell_pct_of_issued'], x['code']))
    footwear_watchlist.sort(key=lambda x: (not x["positive_buy_observed"],
                                            -x["buy_pct_of_issued"], x["code"]))
    status = ("COMPLETE_YTD_RESEARCH_SCOPE_NOT_FORMALLY_CERTIFIED"
              if master and not pending and months
              else "PARTIAL_YTD_BUYER_DISCOVERY_NOT_MARKETWIDE")
    return {"schema": "INSIDER_MARKETWIDE_YTD_V2", "status": status,
            "scope_start_month": "2026-01", "scope_rule": "SINCE_2026",
            "months": months, "listed_otc_issuer_count": len(master),
            "complete_issuer_count": len(complete), "pending_issuer_count": len(pending),
            "observed_positive_issuer_count": len(positive_observed),
            "observed_selling_issuer_count": len(negative_observed),
            "partial_selling_issuer_count": sum(not r["year_to_date_complete"] for r in negative_observed),
            "partial_positive_issuer_count": sum(not r["year_to_date_complete"] for r in positive_observed),
            "verified_detail_month_count": detail_ok,
            "expected_detail_month_count": len(master) * len(months),
            "marketwide_rank_claim_permitted": False,
            "observed_ranking_is_not_full_year_total": bool(pending),
            "holder_identity_formal_certification": False,
            "forward_EPS_PE_Aplus_or_Exit_changed": False,
            "positive_buy_observed_sample_top100": positive_observed[:100],
            "positive_buy_complete_sample_top100": [r for r in complete if r["buy_lots"] > 0][:100],
            "positive_sell_observed_sample_top100": negative_observed[:100],
            "positive_sell_complete_sample_top100": [r for r in sorted(complete, key=lambda x: (-x["sell_pct_of_issued"], x["code"])) if r["sell_lots"] > 0][:100],
            "all_observed_selling": negative_observed,
            "sell_evidence_policy": "MOPS_POST_TRADE_SHA256_OBSERVED_MONTHS_ONLY_IDENTITY_AND_PIT_NOT_CERTIFIED",
            "pending_examples": pending[:60],
            "all_observed_positive": positive_observed,
            "all_complete_sample": complete,
            "footwear_supply_chain_watchlist": footwear_watchlist,
            "footwear_supply_chain_category": "footwear_manufacturing_and_direct_materials"}

def rolling_signal(months, trades, shares):
    """Missing months do not add zeroes. Percent thresholds use exact shares."""
    missing = [m for m in months if m not in trades]
    if len(months) != 12 or missing or not shares or shares <= 0:
        return dict(grade=None, net_pct=None, missing=missing)
    buy = sum(trades[m][0] for m in months)
    sell = sum(trades[m][1] for m in months)
    net = [trades[m][0] - trades[m][1] for m in months]
    total = buy - sell
    grade = next((g for bp, g in [(300, "S+"), (200, "S"), (100, "A+"),
                                  (50, "A"), (10, "B")]
                  if total * 10000 >= shares * bp),
                 "C" if total > 0 else "D" if total < 0 else "NEUTRAL")
    streak = longest = 0
    for value in net:
        streak = streak + 1 if value > 0 else 0
        longest = max(longest, streak)
    return dict(grade=grade, net_pct=100 * total / shares,
                buy_shares=buy, sell_shares=sell, issued_shares=shares,
                net_3m_pct=100 * sum(net[-3:]) / shares,
                accelerating=sum(net[-3:]) > max(0, sum(net[-6:-3])),
                positive_months=sum(v > 0 for v in net),
                longest_streak=longest, current_streak=streak)


def rolling_report(base, months, master):
    rows = {}
    for code, info in master.items():
        trades = {}
        for m in months:
            row = get_json(base / "detail" / m / (code + ".json"))
            if verified_detail_receipt(base, m, code, row):
                trades[m] = row["buy_shares"], row["sell_shares"]
        rows[code] = rolling_signal(months, trades, info.get("issued_shares"))
    ranked = sorted((c for c in rows if rows[c]["grade"] and rows[c]["net_pct"] > 0),
                    key=lambda c: (-rows[c]["net_pct"], -rows[c]["net_3m_pct"], c))
    return dict(months=months, rows=rows, ranked=ranked,
                eligible=sum(r["grade"] is not None for r in rows.values()),
                research_only=True, formal_weight=0,
                identity_and_cost="UNVERIFIED", backtest="PENDING_MATURE_PIT_COHORTS")


def rolling_markdown(report):
    rows = report["rows"]
    lines = ["", "## 近12個月內部人淨買進（研究用）", "",
             f'{report["months"][0]} 至 {report["months"][-1]}，完整 {report["eligible"]}/{len(rows)} 家。',
             "依淨買進占期末股本排序，同率先看近3個月。訊號分級與正式A+無關。未核實個人身分、成本及資金來源。",
             "", "|股票|訊號|淨買張數|占股本|近3月|淨買月數|最長連買|",
             "|---|---|---:|---:|---:|---:|---:|"]
    for code in dict.fromkeys(report["ranked"][:30] + ["8390", "8341", "9802", "6206", "2376", "2330"]):
        r = rows.get(code)
        if not r or r["grade"] is None:
            lines.append(f"|{code}|待補資料|—|—|—|—|—|")
            continue
        lines.append(f'|{code}|{r["grade"]}|{(r["buy_shares"]-r["sell_shares"])/1000:g}|'
                     f'{r["net_pct"]:.4f}%|{r["net_3m_pct"]:.4f}%|{r["positive_months"]}|{r["longest_streak"]}|')
    return lines


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--base", default=str(BASE))
    p.add_argument("--months", type=int, default=None,
                   help="Optional rolling period override; default is current-year reported months")
    p.add_argument("--max-details", type=int, default=360)
    p.add_argument("--gap", type=float, default=2.0)
    p.add_argument("--time-budget-seconds", type=int, default=1200,
                   help="Gracefully stop MOPS HTTP requests with time left for ranking and Git push")
    p.add_argument("--rebuild-only", action="store_true",
                   help="Offline recalculation from already-archived SHA-checked source receipts")
    p.add_argument("--collection-state-file", default=None,
                   help="Original same-run JSON to preserve MOPS request diagnostics after rebase")
    p.add_argument("--asof", default=None, help="Taiwan-local date YYYY-MM-DD")
    args = p.parse_args()
    if ((args.months is not None and not 1 <= args.months <= 36)
            or not 0 <= args.max_details <= 2000
            or not 60 <= args.time_budget_seconds <= 1500):
        p.error("unsafe window, request cap or time budget")
    if bool(args.rebuild_only) != bool(args.collection_state_file):
        p.error("--rebuild-only requires --collection-state-file, and vice versa")
    deadline = time.monotonic() + args.time_budget_seconds
    today = dt.date.fromisoformat(args.asof) if args.asof else dt.datetime.now(TW).date()
    months = months_ending(today, args.months) if args.months is not None else months_year_to_date(today)
    base = Path(args.base)
    previous = None
    if args.rebuild_only:
        previous = get_json(args.collection_state_file)
        if (not isinstance(previous, dict)
                or previous.get("schema") != "INSIDER_MARKETWIDE_YTD_V2"
                or previous.get("months") != months
                or not isinstance(previous.get("collection"), dict)):
            p.error("offline rebase requires a matching verified-run report for this window")
    failures = (previous.get("monthly_master_failures", []) if previous is not None
                else capture_irb(base, months))
    master = irb_master(base, months[-1]) if months else {}
    if master:
        if args.rebuild_only:
            # No MOPS or SIIS HTTP is permitted in this path; rebuild after
            # choosing upstream receipt pointers on concurrent rebase conflicts,
            # and include all distinct archived issuer-month sources.
            state = dict(previous["collection"])
            state["offline_reconciled_after_rebase"] = True
            state["conflicting_receipt_policy"] = "UPSTREAM_POINTER_PREFERRED"
        else:
            state = capture_details(base, months, master, args.max_details, args.gap,
                                    deadline=deadline)
        result = build_ranking(base, months, master)
    else:
        state = {"requested": 0, "succeeded": 0, "errors": [],
                 "blocked": "OFFICIAL_LATEST_MONTH_TWO_MARKET_MASTER_MISSING"}
        result = {"schema": "INSIDER_MARKETWIDE_YTD_V2", "status": "PENDING_TWO_MARKET_OFFICIAL_MASTER_OR_START_MONTH_NOT_YET_REPORTABLE",
                  "scope_start_month": "2026-01", "scope_rule": "SINCE_2026",
                  "months": months, "listed_otc_issuer_count": 0, "complete_issuer_count": 0,
                  "marketwide_rank_claim_permitted": False, "observed_positive_issuer_count": 0,
                  "positive_buy_observed_sample_top100": [], "positive_buy_complete_sample_top100": [],
                  "observed_selling_issuer_count": 0, "positive_sell_observed_sample_top100": [],
                  "positive_sell_complete_sample_top100": [], "all_observed_selling": []}
    if args.months is None and months and today == dt.datetime.now(TW).date():
        window = months_ending(today, 12)
        extra = [m for m in window if m not in months]
        spare = args.max_details - state["requested"]
        if extra and master and spare > 0 and not state.get("stopped") and not args.rebuild_only:
            state["rolling_backfill"] = capture_details(
                base, extra, master, spare, args.gap, deadline=deadline)
        result["rolling_net_12m"] = rolling_report(base, window, master)
    result["attempted_at_utc"] = dt.datetime.now(dt.timezone.utc).isoformat()
    result["collection"] = state
    result["monthly_master_failures"] = failures
    output = ROOT / "tw-market-data" / "rankings" / "insider_marketwide_latest.json"
    put_json(output, result)
    md = ["# 上市櫃內部人2026年起有買進公司／股本比率",
          "", "已完成申報月份：" + ("～".join((months[0], months[-1])) if months else "尚無"),
          f"狀態：{result['status']}；已觀察到買進 {result.get('observed_positive_issuer_count', 0)} 家，"
          f"完整核對本年度 {result['complete_issuer_count']} / {result['listed_otc_issuer_count']} 家",
          "",
          "**只要有已核實的集中市場買進就列入暫時追蹤，不要求先收齊全年月份。**",
          "**部分月份資料只能稱為『已觀察到的買進量』；不是自2026年起算的完整累計，更不是全市場正式名次。**",
          "不把贈與、質押、增資、員工股、人事異動當成市場買進。",
          "內部人帳戶身分去重仍未正式認證；不更改模型EPS、PE、A+、Exit。",
          "", "|樣本序|股票|已核月份|買進張數|賣出張數|買進/股本|淨買/股本|淨買月數|",
          "|---:|---|---:|---:|---:|---:|---:|---:|"]
    for i, r in enumerate(result["positive_buy_observed_sample_top100"], 1):
        md.append(f"|{i}|{r['code']}|{r['observed_month_count']}/{r['expected_ytd_month_count']}|"
                  f"{r['buy_lots']:,.1f}|{r['sell_lots']:,.1f}|"
                  f"{r['buy_pct_of_issued']:.3f}%|{r['net_pct_of_issued']:.3f}%|"
                  f"{r['positive_net_months']}|")
    md.extend(["", "## 集中市場賣出觀察樣本（非正式全市場排行）",
               "只統計已通過 MOPS 原件 SHA256 的實際集中市場賣出；不含申報預定轉讓、質押及贈與。",
               "未核月份不是零賣出；持有人歸戶、歷史 PIT 及因果預測尚未認證。",
               "", "|樣本序|股票|已核月份|賣出張數|買進張數|賣出/股本|淨賣/股本|淨賣月數|最長連續淨賣月|",
               "|---:|---|---:|---:|---:|---:|---:|---:|---:|"])
    for i, r in enumerate(result.get("positive_sell_observed_sample_top100", []), 1):
        md.append(f"|{i}|{r['code']}|{r['observed_month_count']}/{r['expected_ytd_month_count']}|"
                  f"{r['sell_lots']:,.1f}|{r['buy_lots']:,.1f}|"
                  f"{r['sell_pct_of_issued']:.3f}%|{r['net_sell_pct_of_issued']:.3f}%|"
                  f"{r['negative_net_months']}|{r['max_consecutive_net_sell_months']}|")
    md.extend(["", "## 製鞋供應鏈專項（非全市場正式排行）",
               "第三方線索不作買進認證；只列已通過官方MOPS原件SHA256覆核的月份。",
               "部分月份的未核資料不是零買進；持有人正式歸戶仍未認證。",
               "", "|股票|已核月份|市場買進張數|市場賣出張數|狀態|",
               "|---|---:|---:|---:|---|"])
    for rec in result.get("footwear_supply_chain_watchlist", []):
        md.append(f"|{rec['code']}|{rec['observed_month_count']}/{rec['expected_ytd_month_count']}|"
                  f"{rec['buy_lots']:,.3f}|{rec['sell_lots']:,.3f}|{rec['status']}|")
    if "rolling_net_12m" in result:
        md.extend(rolling_markdown(result["rolling_net_12m"]))
    atomic(ROOT / "tw-market-data" / "rankings" / "insider_marketwide_latest.md",
           ("\n".join(md) + "\n").encode("utf-8"))
    print(json.dumps({"status": result["status"], "issuers": len(master),
                      "complete_issuers": result["complete_issuer_count"],
                      "attempts": state["requested"], "successful": state["succeeded"]},
                     ensure_ascii=False))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())

