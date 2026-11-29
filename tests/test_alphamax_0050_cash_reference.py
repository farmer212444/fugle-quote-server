"""Synthetic offline tests for 0050 non-reinvested gross rights reference only."""
from __future__ import annotations

from decimal import Decimal
import json
import tempfile
import unittest

from alphamax.benchmark_0050_cash_reference import build_cash_reference, simulate_holding_period
from tests.test_alphamax_0050_milestones import create_sources
from scripts.tw_history_backfill import combine


class GrossCashReferenceTests(unittest.TestCase):
    def test_split_does_not_create_75pct_fake_crash_and_dividends_accrue_once(self):
        with tempfile.TemporaryDirectory() as temp:
            prices, notices, _ = create_sources(temp)
            report = build_cash_reference(prices, notices)
            self.assertEqual(
                report["status"],
                "RETROSPECTIVE_GROSS_CASH_RIGHTS_REFERENCE_NOT_PIT_OR_TOTAL_RETURN",
            )
            self.assertEqual(report["source_verified_ex_date_events"], 4)
            self.assertEqual(report["notice_originals_reverified"], 6)
            rows = {r["date"]: r for r in report["rows"]}
            before = rows["2025-06-10"]
            after = rows["2025-06-18"]
            self.assertEqual(before["mechanical_units_per_original_pre_split_unit"], 1)
            self.assertEqual(after["mechanical_units_per_original_pre_split_unit"], 4)
            self.assertEqual(before["mechanical_raw_quote_market_value_reference_ntd"], "200.0")
            self.assertEqual(after["mechanical_raw_quote_market_value_reference_ntd"], "200.0")
            self.assertEqual(
                before["mechanical_market_value_plus_gross_rights_reference_ntd"],
                after["mechanical_market_value_plus_gross_rights_reference_ntd"])
            self.assertEqual(rows["2025-01-17"]["cumulative_gross_dividend_rights_reference_ntd"], "2.7")
            self.assertEqual(rows["2025-07-21"]["cumulative_gross_dividend_rights_reference_ntd"], "4.14")
            self.assertEqual(rows["2026-01-22"]["cumulative_gross_dividend_rights_reference_ntd"], "8.14")
            self.assertEqual(rows["2026-07-21"]["cumulative_gross_dividend_rights_reference_ntd"], "10.54")
            self.assertEqual(len([r for r in report["rows"]
                                  if r["dividend_event_source_sha256"]]), 4)
            self.assertEqual(report["after_cost_12m_cohorts_verified"], 0)
            self.assertFalse(report["eligible_for_pit_or_oos_training"])
            self.assertFalse(report["investor_total_return_certified"])
            self.assertFalse(report["independent_total_return_benchmark_certified"])
            self.assertIsNone(report["official_model_winner"])
            self.assertFalse(report["formal_a_plus"])

    def test_entitlement_date_is_not_cash_received_or_scheduled_payment_date(self):
        with tempfile.TemporaryDirectory() as temp:
            prices, notices, _ = create_sources(temp)
            rows = {r["date"]: r for r in build_cash_reference(prices, notices)["rows"]}
            first = rows["2025-01-17"]
            self.assertEqual(first["cumulative_gross_dividend_rights_reference_ntd"], "2.7")
            self.assertEqual(first["of_which_scheduled_payment_date_passed_reference_ntd"], "0")
            self.assertFalse(first["actual_payment_received_verified"])
            self.assertEqual(rows["2025-06-10"]["of_which_scheduled_payment_date_passed_reference_ntd"], "2.7")
            second = rows["2025-07-21"]
            self.assertEqual(second["of_which_scheduled_payment_date_passed_reference_ntd"], "2.7")
            self.assertEqual(second["remaining_notional_payment_scheduled_reference_ntd"], "1.44")
            self.assertTrue(all(row["historical_pit_available_verified"] is False
                                for row in rows.values()))

    def test_missing_exact_ex_date_blocks_all_output(self):
        with tempfile.TemporaryDirectory() as temp:
            prices, notices, _ = create_sources(temp, remove_event="2025-07-21")
            r = build_cash_reference(prices, notices)
            self.assertEqual(r["status"], "BLOCKED_0050_REFERENCE_SOURCE_OR_EVENT_GAPS")
            self.assertEqual(r["rows"], [])
            self.assertIn("EX_DIVIDEND_2:2025-07-21", r["missing_events"])
            self.assertFalse(r["eligible_for_pit_or_oos_training"])

    def test_pinned_reference_price_date_requires_exact_latest_quote(self):
        with tempfile.TemporaryDirectory() as temp:
            prices, notices, packet_file = create_sources(temp)
            doc = json.loads(packet_file.read_text())
            doc["by_month"].pop("2026-11")
            doc["sessions"] = combine(
                {m: item["rows"] for m, item in doc["by_month"].items()},
                "2026-11-20", "0050")
            packet_file.write_text(json.dumps(doc))
            result = build_cash_reference(prices, notices)
            self.assertEqual(result["status"], "BLOCKED_0050_REFERENCE_LAST_RAW_QUOTE_STALE")
            self.assertEqual(result["latest_raw_quote_day"], "2026-07-21")
            self.assertEqual(result["rows"], [])
            self.assertFalse(result["eligible_for_pit_or_oos_training"])

    def test_tampered_normalized_quote_does_not_emit_reference(self):
        with tempfile.TemporaryDirectory() as temp:
            prices, notices, packet_file = create_sources(temp)
            doc = json.loads(packet_file.read_text())
            doc["sessions"][0]["close"] = 99999
            packet_file.write_text(json.dumps(doc))
            with self.assertRaisesRegex(ValueError, "CACHED_DERIVED_SESSIONS_MISMATCH"):
                build_cash_reference(prices, notices)

    def test_wrong_notice_bytes_blocks_all_output(self):
        with tempfile.TemporaryDirectory() as temp:
            prices, notices, _ = create_sources(temp)
            f = next((notices / "originals").glob("dividend_20250717-*.html"))
            f.write_bytes(f.read_bytes() + b"TAMPER")
            r = build_cash_reference(prices, notices)
            self.assertEqual(r["status"], "BLOCKED_0050_REFERENCE_SOURCE_OR_EVENT_GAPS")
            self.assertEqual(r["rows"], [])
            self.assertEqual(r["after_cost_12m_cohorts_verified"], 0)



class CostedIntervalSimulationTests(unittest.TestCase):
    def simulate(self, prices, notices, start, end, **overrides):
        report = build_cash_reference(prices, notices)
        dates = [r["date"] for r in report["rows"] if start <= r["date"] <= end]
        params = dict(start=start, end=end, buy_fee_rate="0.001",
                      sell_fee_rate="0.001", sell_tax_rate="0.001",
                      expected_trading_days=dates)
        params.update(overrides)
        return simulate_holding_period(prices, notices, **params)

    def test_split_and_costs_on_both_sides(self):
        with tempfile.TemporaryDirectory() as temp:
            prices, notices, _ = create_sources(temp)
            out = self.simulate(prices, notices, "2025-06-10", "2025-06-18")
            self.assertEqual(Decimal(out["exit_units"]), 4)
            self.assertEqual(Decimal(out["initial_outlay_ntd"]), Decimal("200.2"))
            self.assertEqual(Decimal(out["net_sale_proceeds_ntd"]), Decimal("199.6"))
            self.assertEqual(Decimal(out["terminal_wealth_ntd"]), Decimal("199.6"))
            self.assertEqual(out["gross_entitlement_events"], [])
            self.assertFalse(out["independent_total_return_benchmark_certified"])
            self.assertEqual(out["after_cost_12m_cohorts_verified"], 0)

    def test_ex_date_entry_excludes_prior_dividend_and_post_split_units(self):
        with tempfile.TemporaryDirectory() as temp:
            prices, notices, _ = create_sources(temp)
            out = self.simulate(prices, notices, "2025-07-21", "2026-01-22")
            self.assertEqual(Decimal(out["exit_units"]), 1)
            self.assertEqual([x["ex_date"] for x in out["gross_entitlement_events"]], ["2026-01-22"])
            self.assertEqual(Decimal(out["simulated_scheduled_cash_ntd"]), 0)
            self.assertEqual(Decimal(out["dividend_receivable_ntd"]), 1)
            self.assertFalse(out["actual_trade_or_payment_verified"])

    def test_exit_ex_date_included_but_not_scheduled_cash(self):
        with tempfile.TemporaryDirectory() as temp:
            prices, notices, _ = create_sources(temp)
            out = self.simulate(prices, notices, "2025-06-18", "2025-07-21")
            self.assertEqual(Decimal(out["dividend_receivable_ntd"]), Decimal("0.36"))
            self.assertEqual(Decimal(out["simulated_scheduled_cash_ntd"]), 0)

    def test_scheduled_cash_only_after_entitlement_and_payment_date(self):
        with tempfile.TemporaryDirectory() as temp:
            prices, notices, _ = create_sources(temp)
            out = self.simulate(prices, notices, "2025-06-18", "2026-01-22")
            self.assertEqual(Decimal(out["simulated_scheduled_cash_ntd"]), Decimal("0.36"))
            self.assertEqual(Decimal(out["dividend_receivable_ntd"]), 1)

    def test_missing_session_blocks_without_return(self):
        with tempfile.TemporaryDirectory() as temp:
            prices, notices, _ = create_sources(temp)
            out = self.simulate(prices, notices, "2025-06-18", "2025-07-21",
                expected_trading_days=["2025-06-18", "2025-06-19", "2025-07-21"])
            self.assertEqual(out["status"], "BLOCKED_0050_SIM_CALENDAR_MISMATCH")
            self.assertIn("2025-06-19", out["missing_sessions"])
            self.assertNotIn("simulated_net_trade_cost_return_before_personal_tax", out)

    def test_negative_fee_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            prices, notices, _ = create_sources(temp)
            with self.assertRaisesRegex(ValueError, "INVALID_COST_RATE"):
                self.simulate(prices, notices, "2025-06-10", "2025-06-18", buy_fee_rate="-0.01")



class IndependentMarketCalendarTests(unittest.TestCase):
    @staticmethod
    def packet(rows):
        return json.dumps({"stat": "OK", "fields": ["日期", "成交股數"],
                           "data": rows}).encode()

    def test_market_calendar_parses_roc_dates(self):
        from alphamax.benchmark_0050_market_calendar import parse_market_sessions
        self.assertEqual(parse_market_sessions(self.packet(
            [["114/01/02", "1,000"], ["114/01/03", "2,000"]]), "202501"),
            ["2025-01-02", "2025-01-03"])

    def test_market_calendar_rejects_bad_rows(self):
        from alphamax.benchmark_0050_market_calendar import parse_market_sessions
        for rows in ([["114/01/02", "0"]],
                     [["114/02/03", "1"]],
                     [["114/01/04", "1"]],
                     [["114/01/02", "1"], ["114/01/02", "2"]]):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                parse_market_sessions(self.packet(rows), "202501")

    def make_receipts(self, root):
        import hashlib
        from datetime import date, timedelta
        from alphamax.benchmark_0050_market_calendar import MONTHS, URL
        receipts, days = [], []
        for month in MONTHS:
            day = date(int(month[:4]), int(month[4:]), 1)
            while day.weekday() >= 5:
                day += timedelta(days=1)
            raw = self.packet([[f"{day.year - 1911}/{day.month:02d}/{day.day:02d}", "1,000"]])
            path = root / (month + ".json")
            path.write_bytes(raw)
            receipts.append({"month": month, "url": URL.format(month=month),
                             "path": path.name, "sha256": hashlib.sha256(raw).hexdigest(),
                             "bytes": len(raw), "session_count": 1})
            days.append(day.isoformat())
        return receipts, days

    def test_replay_requires_all_thirteen_originals(self):
        from pathlib import Path
        from alphamax.benchmark_0050_market_calendar import replay_market_receipts
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            receipts, days = self.make_receipts(root)
            self.assertEqual(replay_market_receipts(root, receipts), days)
            with self.assertRaisesRegex(ValueError, "RECEIPT_COVERAGE"):
                replay_market_receipts(root, receipts[:-1])
            (root / receipts[0]["path"]).unlink()
            with self.assertRaisesRegex(ValueError, "RECEIPT_FILE"):
                replay_market_receipts(root, receipts)

    def test_replay_rejects_changed_bytes_and_counts(self):
        from pathlib import Path
        from alphamax.benchmark_0050_market_calendar import replay_market_receipts
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            receipts, _ = self.make_receipts(root)
            receipts[0]["session_count"] = 2
            with self.assertRaisesRegex(ValueError, "RECEIPT_COUNT"):
                replay_market_receipts(root, receipts)
            receipts[0]["session_count"] = 1
            path = root / receipts[0]["path"]
            path.write_bytes(path.read_bytes() + b" ")
            with self.assertRaisesRegex(ValueError, "RECEIPT_HASH"):
                replay_market_receipts(root, receipts)

    def test_replay_rejects_swapped_month_or_source_identity(self):
        from pathlib import Path
        from alphamax.benchmark_0050_market_calendar import replay_market_receipts
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            receipts, _ = self.make_receipts(root)
            with self.assertRaisesRegex(ValueError, "RECEIPT_IDENTITY"):
                replay_market_receipts(root, list(reversed(receipts)))
            receipts[0]["url"] = "https://example.invalid/"
            with self.assertRaisesRegex(ValueError, "RECEIPT_IDENTITY"):
                replay_market_receipts(root, receipts)

    def test_calendar_source_failure_never_emits_return(self):
        from alphamax.benchmark_0050_market_calendar import capture_pilot
        def missing(url):
            raise OSError("synthetic source failure")
        with tempfile.TemporaryDirectory() as temp:
            result = capture_pilot(temp, temp, temp, fetch=missing)
            self.assertEqual(result["status"], "BLOCKED_0050_INDEPENDENT_CALENDAR")
            self.assertEqual(len(result["errors"]), 13)
            self.assertNotIn("simulation", result)
            self.assertEqual(result["admitted_training_labels"], 0)


if __name__ == "__main__":
    unittest.main()
