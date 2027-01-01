import unittest
from scripts.annual_validation_review import annual_scorecard, build, EXPECTED, historical_diagnostic


def windows(n=12):
    return [dict(signal_at=f"{2013+i}-01-02T16:00:00+08:00",
                 exit_at=f"{2013+i}-12-30T13:30:00+08:00",
                 market_regime="UP" if i%2 else "DOWN",
                 net_return=.18, benchmark_net_return=.10,
                 stress_net_return=.16, stress_benchmark_net_return=.09,
                 model_max_drawdown=.13, benchmark_max_drawdown=.19,
                 selected_parameter_id="fixture") for i in range(n)]


def source(rows):
    return dict(schema="RETURN_MODEL_SEARCH_STATUS_V1", parameter_count=1,
                parameters=[dict(EXPECTED, parameter_id="fixture")],
                observed_at="2026-12-27T12:00:00+08:00", asof_price_date="2026-12-24",
                feature_source_errors=[], calendar_errors=[], regime_source_errors=[],
                horizon_reports=[dict(holding_sessions=252, verified_return_periods=len(rows),
                   walk_forward_test_periods=len(rows), walk_forward_tests=rows,
                   rejected_cohorts=[], rejected_test_periods=[], pending_cohorts=[])])


class AnnualReview(unittest.TestCase):
    def test_legacy_archive_cannot_be_relabelled(self):
        self.assertEqual(build({"parameter_count": 240})["strategy_review_status"],
                         "AWAITING_FIXED_STRATEGY_REPORT")

    def test_zero_outcomes_are_not_a_pass(self):
        r = build(source([]))
        self.assertEqual(r["strategy_review_status"], "AWAITING_FIRST_PROSPECTIVE_OUTCOME")
        self.assertFalse(r["prospective_scorecard"]["descriptive_hurdles_met"])
        self.assertEqual(r["formal_Aplus_created"], 0)

    def test_12_synthetic_positive_windows_are_manual_review_only(self):
        r = build(source(windows()))
        self.assertTrue(r["prospective_scorecard"]["descriptive_hurdles_met"])
        self.assertEqual(r["strategy_review_status"], "FIRST_FORWARD_WINDOW_MET_AWAITING_HISTORICAL_AUDIT")
        self.assertFalse(r["automatic_deployment"])
        self.assertEqual(r["formal_Aplus_created"], 0)

    def historical_fixture(self):
        import datetime as dt
        rows = windows(3)
        for year, row in enumerate(rows, 2024):
            days = [dt.date(year, 1, 1) + dt.timedelta(days=i) for i in range(365)]
            dates = [d.isoformat() for d in days if d.weekday() < 5]
            row.update(signal_at=dates[0]+"T16:00:00+08:00", exit_at=dates[-1]+"T13:30:00+08:00",
                       trading_dates=dates, holding_sessions=len(dates)-1)
        return dict(schema="LEAN_ANNUAL_PROVIDER_SUMMARY_V2",provider="synthetic",
                    strategy=dict(EXPECTED,holding_sessions="CALENDAR_YEAR"),windows=rows)

    def test_three_year_boundary(self):
        h=self.historical_fixture()
        self.assertEqual(build(source([]))["historical_calendar_years"],[2024,2025,2026])
        with self.assertRaisesRegex(ValueError,"THREE_COMPLETE"):
            historical_diagnostic(dict(h,windows=h["windows"]+h["windows"][:2]))
        self.assertTrue(historical_diagnostic(h)["descriptive_hurdles_met"])
        h["windows"][1]["net_return"]=.09
        self.assertFalse(historical_diagnostic(h)["descriptive_hurdles_met"])
        h["windows"][0]["holding_sessions"]-=1
        with self.assertRaisesRegex(ValueError,"COUNT_MISMATCH"):
            historical_diagnostic(h)
        h=self.historical_fixture()
        h["windows"].reverse()
        with self.assertRaisesRegex(ValueError,"YEAR_MISMATCH"):
            historical_diagnostic(h)
        h["schema"]="LEAN_ANNUAL_PROVIDER_SUMMARY_V1"
        with self.assertRaisesRegex(ValueError,"UNSUPPORTED"):
            historical_diagnostic(h)

    def test_one_forward_window_plus_provider_report_is_review_only(self):
        h=self.historical_fixture()
        r=build(source(windows(1)),h)
        self.assertEqual(r["strategy_review_status"], "BOTH_DIAGNOSTIC_HURDLES_MET_MANUAL_REVIEW_ONLY")
        self.assertFalse(r["historical_diagnostic"]["provider_source_authenticity_verified"])
        self.assertEqual(r["formal_Aplus_created"],0)
        h["windows"]=h["windows"][1:]
        self.assertEqual(build(source(windows(1)),h)["external_historical_replay_status"],"INVALID_PROVIDER_SUMMARY")
        h=self.historical_fixture()
        h["windows"][0]["signal_at"]="2012-01-02T16:00:00+08:00"
        with self.assertRaisesRegex(ValueError,"YEAR_MISMATCH"):
            historical_diagnostic(h)

    def test_overlap_and_future_and_missing_periods_block(self):
        rows=windows()
        rows[1]["signal_at"]=rows[0]["signal_at"]
        self.assertEqual(build(source(rows))["strategy_review_status"], "BLOCKED_SOURCE_REVIEW")
        s=source(windows())
        s["observed_at"]="2020-01-01T00:00:00+08:00"
        self.assertEqual(build(s)["strategy_review_status"], "BLOCKED_SOURCE_REVIEW")
        s=source(windows())
        s["horizon_reports"][0]["verified_return_periods"]=13
        self.assertEqual(build(s)["strategy_review_status"], "BLOCKED_SOURCE_REVIEW")

    def test_11_periods_costs_and_single_winner_do_not_pass(self):
        self.assertFalse(annual_scorecard(windows(11))["descriptive_hurdles_met"])
        rows=windows()
        for row in rows:
            row["stress_net_return"]=.04
        self.assertFalse(annual_scorecard(rows)["descriptive_hurdles_met"])
        rows=windows()
        for row in rows[:-1]:
            row["net_return"]=.09
        rows[-1]["net_return"]=10.
        self.assertFalse(annual_scorecard(rows)["descriptive_hurdles_met"])

    def test_total_loss_and_drawdown_and_matured_missing_are_failures(self):
        rows=windows()
        rows[0]["net_return"]=-1
        self.assertFalse(annual_scorecard(rows)["descriptive_hurdles_met"])
        rows=windows()
        rows[0]["model_max_drawdown"]=.35
        self.assertFalse(annual_scorecard(rows)["descriptive_hurdles_met"])
        s=source(windows())
        s["horizon_reports"][0]["pending_cohorts"]=[{"status":"MATURED_AWAITING_REVIEWED_OUTCOME_SOURCES"}]
        self.assertEqual(build(s)["strategy_review_status"],"BLOCKED_SOURCE_REVIEW")


if __name__ == "__main__":
    unittest.main()

class CandidateTests(unittest.TestCase):
    def test_research_only_and_fail_closed(self):
        from scripts.annual_validation_review import research_lane
        data = source([])
        meta = dict(model="test", estimate_vintage="freeze", experiment_id="unique",
                    asof_price_date=data["asof_price_date"])
        pos = dict(market="TWSE", code="0000", reference_close=100, price_date=meta["asof_price_date"])
        screen = dict(inputs_ready=True, parameter=data["parameters"][0], positions=[pos])
        data.update(meta, current_research_screens=dict(meta, screens=[screen]))
        row = dict(pos, rankable=True, recommendation_blocked=False, scenario_upside_pct=30)
        full = dict(meta, all_model_rows=[row])
        def run():
            return research_lane(data, build(data), full)
        self.assertIs(run()["candidates"][0]["formal_Aplus"], False)
        for key, val in (("recommendation_blocked",True),("scenario_upside_pct",29.9),
                         ("reference_close",99),("certification",{"gates_failed":["cash"]})):
            old = row.get(key)
            row[key] = val
            self.assertEqual(run()["candidates"], [])
            row[key] = old
        full["estimate_vintage"] = "different"
        self.assertEqual(run()["status"], "MISSING_OR_MISMATCHED_VINTAGE")
        self.assertEqual(research_lane({}, build({}), {})["candidates"], [])

class CashReviewTests(unittest.TestCase):
    def test_join_never_promotes_and_preserves_missing(self):
        from scripts.annual_validation_review import cash_review
        meta=dict(estimate_vintage="2026-12-28T16:00:00+08:00",asof_price_date="2026-12-28")
        queue=[dict(code=str(i),market="TWSE",name="sample") for i in range(4)]
        work=dict(meta,status="REVIEW_QUEUE_ONLY",first20=["0","1"],queue=queue)
        review=dict(issuer_worklist=work,research_only=dict(status="RESEARCH_ONLY"))
        audit=[dict(q,lean_facts=dict(net_income_ttm_k=10,ocf_ttm_k=n,ocf_to_net_income=r))
               for q,(n,r) in zip(queue,[(8,.8),(-2,-.2),(3,.9)])]
        data=dict(meta,lean_screen_audit=audit)
        r=cash_review(data,review)
        self.assertEqual(r["all_candidates"],dict(MEETS=1,BELOW=1,UNKNOWN=2))
        self.assertEqual(r["first20"]["UNKNOWN"],0)
        self.assertEqual(r["formal_gates_added"],0)
        self.assertFalse(cash_review(dict(data,estimate_vintage="old"),review)["rows"])
        self.assertFalse(cash_review(dict(data,lean_screen_audit=audit+audit),review)["rows"])
