# Lean value research (fixed baseline)

This is a **simplification of research selection, not proof of return improvement**.
The existing official data collection, audit gates, immutable historical receipts,
transaction cost controls and A+ certification remain intact.

## Default research rules

- Read existing TWSE/TPEX daily turnover, MOPS quarterly income and cash-flow
  aggregates and existing issuer/risk ledger. No new scraped source or bespoke
  forecast model is required.
- Indicative trailing basic EPS = current cumulative EPS + preceding full-year
  EPS − prior same-quarter cumulative EPS. For Q4 use the reported full year.
  Apply a positive PE of at most 15, nondeclining same-quarter cumulative
  revenue, operating profit and EPS, positive trailing operating profit, and
  trailing operating cash flow/net income at least 0.8.
- Require 20 archived daily observations for each issuer, median turnover at
  least NT$12 million, known non-financial industry, no known governance,
  material insider-sale, unresolved capital-structure or one-off earnings flags.
  Unknown inputs do not become zero. Known flags are not exhaustive assurances.
- Rank by realized earnings yield, equivalent to ascending trailing PE.
  Select at most 15 companies, equal target weight 1/15, at most three per
  industry; unallocated weight remains cash. The strategy is a fixed
  252-trading-session **prospective hypothesis**, not a tuned optimum. Evaluate the first verified
  completed prospective cohort directly, without needless parameter-fitting
  periods. The original formal inference sample floor remains separate.
- Financial firms need separate valuation; this model also underweights
  expensive growth stocks and will miss some early turnarounds. Dividend yield,
  debt, margin, customer concentration, and sector-cycle normalization remain
  important individual checks. Existing execution tests assume NT$10 million
  research capital, not a personalized NT$50 million allocation. The old 13 A+ gates are not replaced by this screen.

## Run

```sh
# Current-only inspection; verifies the full risk-ledger receipt.
python scripts/lean_value_inputs.py --data-root tw-market-data
# Existing research pipeline's default stage: one registered hypothesis.
python scripts/return_model_search.py --data-root tw-market-data
# Historical research grid preserved, separate output, manual only.
python scripts/return_model_search.py --data-root tw-market-data --legacy
python -m unittest -v tests.test_lean_value_inputs
```

The default report is `rankings/latest_return_model_search.json` and its Markdown
version, with full current exclusion reasons and input fingerprints. Original
registrations and cohorts are preserved. Existing collection queues remain for
review of previously frozen cohorts; no new scheduled workflow or trading
permission is introduced.

The first snapshot check (official archived prices 2026-12-24 and financial
period 2026-Q3, pinned source commit
`816b091f2ad3d143d9337cb8e8ffbe13a983bc0d`) selected 15 from 56 preliminarily
eligible of 2,003 priced issuers. This is not a realized-return test; no
historical list or A+ was generated.

## Calibrate with existing licensed data rather than building another database

Prefer an authorized FinLab or TEJ point-in-time financial/price dataset and the
provider's existing backtest facilities. Do not copy, scrape or commit licensed
raw data, API tokens or credentials to this repository.

- [FinLab documentation](https://doc.finlab.tw/) (data availability and
  simulation). [TWSE datasets](https://www.twse.com.tw/) supply the public
  market reference. [TEJ](https://www.tejwin.com/) is an alternative commercial
  source for historical security and company-action coverage.
- Require historical issuer universe including exits, actual financial
  publication timestamps/revisions, split-adjusted price/share basis,
  dividends/rights/delistings, historical classifications, meaningful turnover
  and tradeability. Do not substitute today's lists, financial revisions or
  risk flags for historical observations.
- Use one locked rule set with historical entry only after information was
  public, next executable open, compare total returns net of costs to 0050.
  Keep initial calibration and later untouched test separate. Report annual
  returns, total CAGR, drawdown, turnover, excess return, and sensitivity to
  doubled non-tax costs. If a provider cannot reproduce historical risk or
  cashflow gates, label its result a partial-factor diagnostic (not model validation).
- The annual horizon cannot satisfy the existing 60 nonoverlapping OOS-period
  bar with a typical 20-year provider history. Do not pretend otherwise, lower
  A+ gates, overlap periods to inflate samples, or assert a verified winner.
  A practicable formal certification change would require a separately agreed
  protocol. The provider backtest is blocked until authorized data are available.

Current basic-EPS bridge is indicative and may be distorted by changes in
shares outstanding. The 20 observed archived days are not an independently
certified exchange calendar. These limitations, plus unverified earnings
normalization, mean candidates must be reviewed before trading.

## Annual review route (2026-12-27)

See [LEAN_ANNUAL_REVIEW_V1](README_ANNUAL_APLUS_REVIEW.md) for the separately agreed, fixed 12-window retrospective diagnostic plus first genuine forward-year review. Neither replaces the existing formal inference or issuer certification automatically.
