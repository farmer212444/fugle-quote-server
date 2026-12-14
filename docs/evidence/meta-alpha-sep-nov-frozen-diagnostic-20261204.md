# Meta-Alpha frozen selection diagnostic — 2026-12-04

Status: actual archive quote arithmetic, NOT verified net total return, NOT formal OOS. Source checkout d85755df6a37e0e5025af9e2ecbc892b97c6aa2e. No forecast changes or orders.

## Frozen selection and data
- tw-market-data/experiments/forward_top30_0050_v1/monthly/2026-10.json (blob d0c22e477b64e4dd9e73b9c8412fdeaf8c91aa0f); V8.10.3; selection committed 2026-10-22T18:07:23.510694Z; 30 distinct market/code legs. All 30 frozen reference closes matched 2026-10-22 price file (111c4b7a94b802df83e5db31f1d21fa7f780acdd).
- tw-market-data/prices/2026-10-27.json (36ef3d6a0c50422d8fbacf8d119ced178be55664), 2026-10-30.json (6d5f908a6f4f97c8e177a2e6e979ebb4e4a033d7), 2026-11-30.json (1676c9ae68b56cb12d0bab9a1107b2cbdfda1309).
- 0050 benchmark months 2026-10.json (c81e57f5788b0e95348c532519ffe6d43d256717), 2026-11.json (081d38ab45aa8703db28d96a8cb6cd072a96d2f6) under tw-market-data/benchmarks/0050/months.
- September: no monthly selection located in inspected experiment archive; no full-market September close file there. October: late-month cohort only. November: monthly selection blocked by TOP30_NOT_PRIMARY_ORIGINAL_NUMERIC_COHORT; separate dated 11/9 experimental selection exists. Do not infer missing month returns.

## Computed results
All 30 legs matched all observation endpoints, simple arithmetic mean of individual percentage raw price changes; each row resets equal weights at start of stated observation. Not portfolio NAV or actual executable fills. 0050 raw price benchmark uses same open/close endpoints. No corporate-action adjustment, fee/tax, slippage, capacity or verified calendar completeness. Original response SHA256 not independently rehashed in this session.

| Interval | Top10 mean % | Top30 mean % | 0050 % | Top30 positive count |
|---|---:|---:|---:|---:|
| 10/27 open–10/30 close | -4.7325365376 | -2.7319951911 | -2.0074696545 | 3 |
| 10/30 close–11/30 close | -10.6684126034 | -12.3209364239 | -7.6703191996 | 3 |
| 10/27 open–11/30 close | -14.6673076016 | -14.6386025739 | -9.5238095238 | 2 |

Through November top30 raw gap -5.1147930501 pp; top10 1/10 positive. Within selected 30, rank IC (Spearman of rank order and outcome rank order, not market IC) -0.2008898776. Rank buckets 1–10, 11–20, 21–30: -14.6673%, -13.7103%, -15.5382%. Worst 1795 -39.3162%, 5439 -39.0519%, 6165 -28.3077%. 2471 +27.2201%. Ranking on 10/30-to-11/30 paired positive finite raw closes, 4-digit codes in both TWSE/TPEX files: 1946 rows; mean -12.2706332775%, 191 positive. Not certified whole-market historical universe. Top100 threshold +4.5353982301%, only 2471 (+31.8%) from the October frozen Top30 in that raw top100. November 9 cohort (tw-market-data/experiments/benchmark_cohorts/taiex-tr-067c0643b7f5719947c213ef/1c5f15914c7efbdebf038c1e.json) 30/30 close pairs through November 30: -5.4783755080%, 3 positive vs raw 0050 -0.5643919959%; overlapping dates, not independent evidence.

## Optimization decision (proposed shadow-only, no new fitted weights)
1. Do not promote Base-upside-only ranking to champion. Keep as fixed comparison; evidence is a warning not long-run rejection.
2. Pre-register quality/value and quality/value + independent 12–2 momentum/liquidity challengers, and timestamped revision/inflection challenger; reuse existing factor and execution modules. No parameter search on this diagnostic.
3. Require paired independent net total returns, common investable universe, verified corporate actions and cost/fillability, drawdown, turnover and untouched holdout before promotion. Distinguish market-wide vs selected-cohort IC, and mark missing periods null. No formal A+ override; no trades.
4. Reproduce by reading the pinned paths above, joining by (market, code), using raw price ratio minus one, and averaging only when all required legs matched. Missing data must suppress full-cohort mean; no imputation or survivor-only substitute.

Formal net total return: null. Certified OOS periods added: 0. This is a completed diagnostic calculation, not an executable backtest or verified model improvement.
