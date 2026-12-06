"""Bounded official document discovery pilot. No historical availability claim."""
import hashlib
import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode, urlsplit, urljoin
from urllib.request import Request, urlopen

HOST = "doc.twse.com.tw"
BASE = "https://" + HOST + "/server-java/t57sb01"
ISSUER = "6967"
YEAR = "114"
FILE = "202502_6967_AI1.pdf"
ROOT = Path("alphamax-filing-document-probe")

def fetch(url, limit):
    req = Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept": "*/*"})
    with urlopen(req, timeout=25) as response:
        final = urlsplit(response.geturl())
        if final.scheme != "https" or final.netloc != HOST or response.status != 200:
            raise ValueError("UNEXPECTED_RESPONSE")
        raw = response.read(limit + 1)
        if len(raw) > limit:
            raise ValueError("RESPONSE_TOO_LARGE")
        return raw, response.geturl(), response.headers.get("Content-Type", "")

def preserve(report, name, url, limit):
    raw, final, content_type = fetch(url, limit)
    (ROOT / name).write_bytes(raw)
    report["receipts"].append({
        "path": name, "requested_url": url, "response_url": final,
        "content_type": content_type, "bytes": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "captured_at_utc": datetime.now(timezone.utc).isoformat(),
    })
    return raw

def html(raw):
    body = raw.decode("cp950", errors="replace")
    if "查詢過量" in body or "請稍後再查詢" in body:
        raise ValueError("OFFICIAL_RATE_LIMIT")
    return body

def main():
    ROOT.mkdir(exist_ok=True)
    report = {"issuer": ISSUER, "fiscal_period": "2025Q2",
              "status": "BLOCKED_DOCUMENT_DISCOVERY", "receipts": [],
              "documents_requested": 1, "pdf_downloaded": 0,
              "first_publication_verified": False, "revision_chain_verified": False,
              "complete_statements_content_verified": False,
              "historical_pit_batches_admitted": 0, "errors": []}
    try:
        query = BASE + "?" + urlencode({"step": 1, "co_id": ISSUER, "year": YEAR, "mtype": "A"})
        page = html(preserve(report, "list.html", query, 2_000_000))
        files = re.findall(r"""readfile2\s*\(\s*["']A["']\s*,\s*["']6967["']\s*,\s*["']([^"']+)["']""", page, re.I)
        report["candidate_filenames"] = sorted(set(files))
        if FILE not in files:
            raise ValueError("TARGET_FILING_NOT_FOUND_IN_OFFICIAL_LIST")
        time.sleep(2)
        detail = BASE + "?" + urlencode({"step": 9, "kind": "A", "co_id": ISSUER, "filename": FILE})
        page = html(preserve(report, "download-link.html", detail, 2_000_000))
        paths = sorted(set(re.findall(r"""(/pdf/[A-Za-z0-9_.-]+\.pdf)""", page, re.I)))
        if len(paths) != 1:
            raise ValueError("TEMPORARY_PDF_LINK_MISSING_OR_AMBIGUOUS")
        time.sleep(2)
        pdf = preserve(report, FILE, urljoin(BASE, paths[0]), 40_000_000)
        if not pdf.startswith(b"%PDF-") or b"%%EOF" not in pdf[-4096:]:
            raise ValueError("INVALID_PDF_SIGNATURE")
        report["pdf_downloaded"] = 1
        report["status"] = "CURRENT_DOCUMENT_BYTES_CAPTURED_NOT_HISTORICAL_PIT"
    except (OSError, ValueError, TypeError) as exc:
        report["errors"].append(str(exc))
    (ROOT / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(report, ensure_ascii=False))
    # A blocked source probe is a failed acquisition, not a passed data gate.
    return 0 if report["pdf_downloaded"] == 1 else 1

if __name__ == "__main__":
    raise SystemExit(main())
