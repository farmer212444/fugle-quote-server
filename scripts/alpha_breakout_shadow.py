"""Price/volume breakout research overlay; never a buy signal or A+ gate.

Run: python scripts/alpha_breakout_shadow.py --asof 2026-10-13
Test: python scripts/alpha_breakout_shadow.py --self-test
Archived bars may be captured after asof. This is a retrospective diagnostic,
not an original historical alert or a certified point-in-time backtest.
"""
import argparse
import datetime as dt
import json
import math
import statistics
import unittest
from pathlib import Path

WINDOW = 20
POLICY = "BREAKOUT_SHADOW_V1_EXPLORATORY"

def positive(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value > 0

def evaluate(doc, asof):
    """Only dates <= asof may affect the signal. No zero-fill or stale quote."""
    dt.date.fromisoformat(asof)
    code, market = str(doc["issuer"]), doc["market"]
    rows = doc.get("sessions")
    if not isinstance(rows, list):
        return {"code": code, "market": market, "status": "INVALID_SESSIONS"}
    eligible = {}
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("date"), str):
            return {"code": code, "market": market, "status": "INVALID_ROW"}
        date = row["date"]
        if date > asof:
            continue
        dt.date.fromisoformat(date)
        if date in eligible:
            return {"code": code, "market": market, "status": "DUPLICATE_SESSION"}
        if str(row.get("code")) != code or row.get("market") != market:
            return {"code": code, "market": market, "status": "ISSUER_MISMATCH"}
        eligible[date] = row
    out = {"code": code, "market": market, "asof": asof, "formal_Aplus": False}
    if asof not in eligible:
        return dict(out, status="NO_ASOF_BAR")
    dates = sorted(eligible)[-WINDOW-1:]
    if len(dates) < WINDOW+1:
        return dict(out, status="INSUFFICIENT_PRIOR_SESSIONS")
    bars = [eligible[d] for d in dates]
    if (dt.date.fromisoformat(dates[-1])-dt.date.fromisoformat(dates[0])).days > 45:
        return dict(out, status="STALE_OR_SPARSE_HISTORY")
    if any((dt.date.fromisoformat(b)-dt.date.fromisoformat(a)).days > 7
           for a,b in zip(dates, dates[1:])):
        return dict(out, status="LONG_SESSION_GAP_REVIEW_REQUIRED")
    if not all(positive(b.get(k)) for b in bars for k in ("close","volume_shares","turnover_ntd")):
        return dict(out, status="INVALID_PRICE_VOLUME_OR_TURNOVER")
    prior, today = bars[:-1], bars[-1]
    close = today["close"]
    gain = close/prior[-1]["close"]-1
    relative_volume = today["volume_shares"]/statistics.median(b["volume_shares"] for b in prior)
    prior_high = max(b["close"] for b in prior)
    turnover_median = statistics.median(b["turnover_ntd"] for b in prior)
    # Discovery separate from execution: a previously illiquid issuer remains visible.
    flags = []
    if relative_volume >= 3 and gain >= .03:
        flags.append("VOLUME_PRICE_ACCELERATION")
    if close > prior_high and relative_volume >= 2 and gain >= .02:
        flags.append("TWENTY_SESSION_CLOSE_BREAKOUT")
    return dict(out, status="WATCH" if flags else "NO_SIGNAL", flags=flags,
                close=close, daily_return_pct=round(100*gain,4),
                relative_volume=round(relative_volume,4),
                prior_20_close_high=prior_high, prior_20_turnover_median_ntd=turnover_median,
                low_liquidity_warning=turnover_median < 12_000_000,
                prior_start=dates[0], prior_end=dates[-2],
                corporate_actions_reviewed=False, calendar_coverage_verified=False,
                source_pit_verified=False, execution_ready=False)

def scan(root, asof):
    results, errors = [], []
    for path in sorted(root.glob("*/*.json")):
        try:
            doc=json.loads(path.read_text(encoding="utf-8"))
            if path.stem != str(doc["issuer"]) or path.parent.name != doc["market"]:
                raise ValueError("PATH_ISSUER_MISMATCH")
            results.append(evaluate(doc, asof))
        except (ValueError, KeyError, TypeError, OSError, OverflowError) as exc:
            errors.append({"path":str(path),"error":str(exc)})
    watch=sorted((r for r in results if r["status"]=="WATCH"),
                 key=lambda r:(-len(r["flags"]),-r["relative_volume"],r["market"],r["code"]))
    from collections import Counter
    return {"policy":POLICY,"asof":asof,"scope":"AVAILABLE_HISTORY_FILES_ONLY",
            "historical_original_alert":False,"backtest_validated":False,
            "formal_Aplus_count":0,"status_counts":dict(Counter(r["status"] for r in results)),
            "file_error_count":len(errors),"errors":errors,"watch":watch,"all_rows":results}

class TestOverlay(unittest.TestCase):
    def fixture(self):
        start=dt.date(2026,9,1)
        rows=[dict(date=(start+dt.timedelta(days=i)).isoformat(), code="X",market="TWSE",
                   close=50,volume_shares=100,turnover_ntd=5000) for i in range(21)]
        rows[-1].update(close=53,volume_shares=500,turnover_ntd=26500)
        return dict(issuer="X",market="TWSE",sessions=rows)
    def test_low_liquidity_does_not_hide_watch(self):
        r=evaluate(self.fixture(),"2026-09-21")
        self.assertEqual(r["status"],"WATCH")
        self.assertEqual(len(r["flags"]),2)
        self.assertTrue(r["low_liquidity_warning"])
        self.assertFalse(r["execution_ready"])
    def test_future_row_invariant(self):
        doc=self.fixture()
        before=evaluate(doc,"2026-09-21")
        doc["sessions"].append(dict(doc["sessions"][-1],date="2026-09-22",close=999))
        self.assertEqual(before,evaluate(doc,"2026-09-21"))
    def test_missing_history(self):
        doc=self.fixture();doc["sessions"].pop(0)
        self.assertEqual(evaluate(doc,"2026-09-21")["status"],"INSUFFICIENT_PRIOR_SESSIONS")
    def test_no_stale_price(self):
        self.assertEqual(evaluate(self.fixture(),"2026-09-22")["status"],"NO_ASOF_BAR")
    def test_duplicate_rejected(self):
        doc=self.fixture();doc["sessions"].append(doc["sessions"][0])
        self.assertEqual(evaluate(doc,"2026-09-21")["status"],"DUPLICATE_SESSION")
    def test_long_gap_not_daily_return(self):
        doc=self.fixture()
        doc["sessions"][-1]["date"]="2026-10-02"
        self.assertEqual(evaluate(doc,"2026-10-02")["status"],"LONG_SESSION_GAP_REVIEW_REQUIRED")
    def test_flat_volume(self):
        doc=self.fixture();doc["sessions"][-1]["volume_shares"]=100
        self.assertEqual(evaluate(doc,"2026-09-21")["status"],"NO_SIGNAL")

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--asof")
    parser.add_argument("--root",type=Path,default=Path("tw-market-data/prices/issuer_history"))
    parser.add_argument("--out",type=Path)
    parser.add_argument("--self-test",action="store_true")
    args=parser.parse_args()
    if args.self_test:
        unittest.main(argv=["alpha_breakout_shadow"],verbosity=2)
        return
    if not args.asof:
        parser.error("--asof required")
    dt.date.fromisoformat(args.asof)
    report=scan(args.root,args.asof)
    rendered=json.dumps(report,ensure_ascii=False,indent=2)
    if args.out:
        if args.out.exists():
            raise FileExistsError("Refuse to overwrite prior research report")
        args.out.parent.mkdir(parents=True,exist_ok=True)
        with args.out.open("x",encoding="utf-8") as handle:
            handle.write(rendered+"\n")
    else:
        print(rendered)

if __name__=="__main__":
    main()
