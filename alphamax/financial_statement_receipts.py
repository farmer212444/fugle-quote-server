"""Reconcile a current MOPS statement to a historical correction notice.

The current historical-period query is a mutable view. Its capture cannot
recover the originally uploaded filing or its publication time.
"""
from __future__ import annotations

from datetime import datetime, timezone
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from alphamax.core import ContractError
from alphamax.financial_notice_receipts import Page, audit_archive, compact

URL = "https://mopsov.twse.com.tw/mops/web/ajax_t164sb03"
SCHEMA = "ALPHAMAX_6967_CURRENT_STATEMENT_CORRECTION_REPLAY_V1"
FORM = {"step": "1", "firstin": "ture", "off": "1",
        "queryName": "co_id", "inpuType": "co_id", "TYPEK": "all",
        "isnew": "false", "co_id": "6967", "year": "114", "season": "02"}
ORIGINAL = "originals/6967_2025q2_current_balance_sheet.html.gz"
TARGET = "母公司暨子公司所持有之母公司庫藏股股數(單位:股)"


def parse_statement(raw):
    page = Page(raw)
    visible = compact("".join(page.text))
    if ("本資料由汎瑋材料公司提供" not in visible
            or "合併資產負債表" not in visible
            or "民國114年第2季" not in visible
            or "114年06月30日" not in visible):
        raise ContractError("CURRENT_STATEMENT_ISSUER_OR_PERIOD_MISMATCH")
    rows = [r["cells"] for r in page.rows if r["cells"] and r["cells"][0] == TARGET]
    if len(rows) != 1 or len(rows[0]) != 7 or not re.fullmatch(r"[0-9,]+", rows[0][1]):
        raise ContractError("CURRENT_STATEMENT_TARGET_ROW_NOT_UNIQUE")
    return int(rows[0][1].replace(",", ""))


def fetch_statement(url=URL, form=FORM):
    if url != URL or form != FORM:
        raise ContractError("CURRENT_STATEMENT_QUERY_MISMATCH")
    request = Request(url, data=urlencode(form).encode(),
                      headers={"User-Agent": "Mozilla/5.0",
                               "Content-Type": "application/x-www-form-urlencoded",
                               "Referer": "https://mopsov.twse.com.tw/mops/web/t164sb03"})
    with urlopen(request, timeout=25) as response:
        if response.status != 200 or response.geturl().split("?")[0] != URL:
            raise ContractError("CURRENT_STATEMENT_HTTP_RESPONSE_INVALID")
        return response.read(2_000_001)


def capture(root, *, fetch=fetch_statement):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    raw = fetch(URL, FORM)
    count = parse_statement(raw)
    relative = root / ORIGINAL
    relative.parent.mkdir(parents=True, exist_ok=True)
    packed = gzip.compress(raw, mtime=0)
    if relative.exists() and gzip.decompress(relative.read_bytes()) != raw:
        raise ContractError("CURRENT_STATEMENT_ORIGINAL_IMMUTABILITY_CONFLICT")
    if not relative.exists():
        relative.write_bytes(packed)
    receipt = {"schema": SCHEMA, "source_url": URL, "method": "POST",
               "request_form": FORM, "observed_at": datetime.now(timezone.utc).isoformat(),
               "original_path": ORIGINAL, "original_bytes": len(raw),
               "original_sha256": sha256(raw).hexdigest(),
               "archive_sha256": sha256(relative.read_bytes()).hexdigest(),
               "currently_displayed_shares": count,
               "first_filing_original_available": False,
               "original_filing_time_verified": False}
    path = root / "receipt.json"
    if path.exists() and json.loads(path.read_text()) != receipt:
        raise ContractError("CURRENT_STATEMENT_RECEIPT_IMMUTABILITY_CONFLICT")
    if not path.exists():
        path.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
    return receipt


def replay(root, notice_root):
    root = Path(root)
    receipt = json.loads((root / "receipt.json").read_text())
    expected = {"schema": SCHEMA, "source_url": URL, "method": "POST",
                "request_form": FORM, "original_path": ORIGINAL,
                "first_filing_original_available": False,
                "original_filing_time_verified": False}
    if any(receipt.get(k) != v for k, v in expected.items()):
        raise ContractError("CURRENT_STATEMENT_RECEIPT_IDENTITY_MISMATCH")
    when = datetime.fromisoformat(receipt["observed_at"])
    if when.tzinfo is None or when > datetime.now(timezone.utc):
        raise ContractError("CURRENT_STATEMENT_CAPTURE_CLOCK_INVALID")
    packed = (root / ORIGINAL).read_bytes()
    if sha256(packed).hexdigest() != receipt["archive_sha256"]:
        raise ContractError("CURRENT_STATEMENT_ARCHIVE_HASH_MISMATCH")
    raw = gzip.decompress(packed)
    if (len(raw) != receipt["original_bytes"]
            or sha256(raw).hexdigest() != receipt["original_sha256"]):
        raise ContractError("CURRENT_STATEMENT_ORIGINAL_HASH_MISMATCH")
    count = parse_statement(raw)
    notice = audit_archive(notice_root)
    corrections = [e for e in notice["events"] if e["kind"] == "ixbrl_correction"]
    if (notice["verified_notices"] != 2 or len(corrections) != 1
            or count != receipt["currently_displayed_shares"]
            or count != corrections[0]["after_shares"]):
        raise ContractError("CURRENT_STATEMENT_CORRECTION_RECONCILIATION_FAILED")
    return {"schema": SCHEMA,
            "status": "CURRENT_MUTABLE_STATEMENT_MATCHES_CORRECTION_NOT_HISTORICAL_PIT",
            "issuer": "6967", "period": "2025Q2",
            "before_shares_announced": corrections[0]["before_shares"],
            "after_shares_announced": corrections[0]["after_shares"],
            "current_statement_shares": count,
            "current_statement_original_sha256": receipt["original_sha256"],
            "notice_pairs_reverified": notice["verified_notices"],
            "first_filing_original_available": False,
            "first_filing_upload_time_verified": False,
            "corrected_upload_time_verified": False,
            "admitted_historical_PIT_batches": 0, "formal_a_plus": False}


if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument("--output-dir", required=True)
    p.add_argument("--notice-dir", required=True)
    p.add_argument("--verify-only", action="store_true")
    args = p.parse_args()
    if not args.verify_only:
        capture(args.output_dir)
    print(json.dumps(replay(args.output_dir, args.notice_dir), ensure_ascii=False))
