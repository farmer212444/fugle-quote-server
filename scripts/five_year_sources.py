"""First-pass inventory only. Never infer dividends, fills, or historical returns."""
import json
import time
from pathlib import Path
from scripts.annual_validation_review import HISTORY
from scripts.tw_history_backfill import request, historical_url, parse
from scripts.history_archive import archive_original, verify_original, canonical, digest


def dependencies(year):
    # Latest normally available annual-start statements. Check actual release
    # dates independently; these are retrieval targets, not PIT admissions.
    return [f"{y}-Q{q}" for y,q in ((year-1,3),(year-2,4),(year-2,3))]


def inventory(root, output, fetch=request, delay=1):
    output.mkdir(parents=True, exist_ok=True)
    report = dict(years={}, formal_Aplus_created=0, total_return_verified=False,
                  calendar_verified=False, financial_pit_verified=False)
    failures = 0
    for year in HISTORY:
        missing = []
        for period in dependencies(year):
            for market in ("TWSE","TPEX"):
                for kind in ("income","cashflow"):
                    path = root/"fundamentals"/period/f"{market}_{kind}.json"
                    if not path.is_file():
                        missing.append(str(path.relative_to(root)))
        info = report["years"][str(year)] = dict(missing_mirror_files=missing,
            required_periods=dependencies(year), benchmark_gaps={}, trading_date_candidates=[])
        for m in range(1,13):
            month = f"{year}-{m:02d}"
            url = historical_url("0050",month)
            pointer = output/(month+".json")
            try:
                if pointer.exists():
                    ref = json.loads(pointer.read_text())
                else:
                    if failures >= 3:
                        info["benchmark_gaps"][month] = "DEFERRED_AFTER_ERRORS"
                        continue
                    time.sleep(delay)
                    raw = fetch(url)
                    rows = parse(raw,"0050",month)
                    ref = archive_original(output,"TWSE","0050-"+month,url,raw,rows)
                raw = verify_original(output,ref)
                rows = parse(raw,"0050",month)
                if (ref["identity"] != "0050-"+month or ref["market"] != "TWSE"
                    or ref["source_url"] != url or digest(canonical(rows)) != ref["parsed_rows_sha256"]
                    or not all(r.get("open") and r.get("close") for r in rows)):
                    raise ValueError("BENCHMARK_SOURCE_MISMATCH")
                if not pointer.exists():
                    pointer.write_text(json.dumps(ref,indent=2)+"\n")
                info["trading_date_candidates"].extend(r["date"] for r in rows)
                failures = 0
            except (ValueError, KeyError, TypeError, OSError, EOFError) as e:
                failures += 1
                info["benchmark_gaps"][month] = type(e).__name__ + ": " + str(e)[:100]
        info["observed_sessions"] = len(info["trading_date_candidates"])
    (output/"inventory.json").write_text(json.dumps(report,indent=2,ensure_ascii=False)+"\n")
    return report


if __name__ == "__main__":
    data = inventory(Path("tw-market-data"),Path("annual-source-audit"))
    for y,row in data["years"].items():
        print(y, "0050 missing months",len(row["benchmark_gaps"]),
              "observed sessions",row["observed_sessions"],
              "missing statement mirrors",len(row["missing_mirror_files"]))
