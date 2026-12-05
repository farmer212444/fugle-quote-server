"""Research-only null simulation accompanying mature-engine protocol PR #211.

Not a Taiwan equity backtest, not evidence of expected alpha, not an A+ gate.
Demonstrates that even HAC can be poorly sized for short histories of long
overlapping labels. Requires numpy, scipy and statsmodels; do not change main
dependencies or production policy. Run: python scripts/meta_alpha_overlap_null_diagnostic.py

Proposed next research comparison (not yet implemented or accepted):
* Freeze a genuine chronological outer holdout; purge label intervals crossing
  the boundary and embargo where needed. Keep actual 12-month labels, exact
  416-calendar-day legacy horizon separately, PIT and executable net returns.
* Compare one continuous capital-constrained portfolio NAV on identical dates
  against costed 0050, equal weight and simple factor baselines; TAIEX TR reference.
* Use arch.bootstrap.StationaryBootstrap and SPA on aligned OOS loss/return
  differences, preserving time and cross-model dependence. Freeze block lengths
  and multiplicity rules before testing; test size and power under overlap,
  serial dependence, common market shocks and regime changes. No naive iid CI.
* Report overlapping and nonoverlapping counts, sensitivity and uncertainty;
  no claim that the alternative equals 24 independent windows. Separate issuer
  forecast probability calibration from portfolio return inference. If power,
  coverage or assumptions fail, return BLOCKED.
* Existing 13 gates, 30%/35%, mature 12-month OOS, and legacy window policy stay
  unchanged pending independent review and explicit acceptance.
References:
https://www.federalreserve.gov/econres/ifdp/inference-in-long-horizon-regressions.htm
https://arch.readthedocs.io/en/stable/multiple-comparison/generated/arch.bootstrap.SPA.html
https://doi.org/10.1016/j.jeconom.2022.10.009
"""
import json
import numpy as np
from scipy.stats import t
import statsmodels.api as sm


def main():
    rng = np.random.default_rng(20261203)
    n, h, reps = 120, 12, 2000
    a = np.array([np.convolve(rng.normal(0, 1, n), np.ones(h), mode="valid")
                  for _ in range(reps)])
    m = a.shape[1]
    naive = a.mean(1) / (a.std(1, ddof=1) / np.sqrt(m))
    hac = np.array([sm.OLS(y, np.ones((m, 1))).fit(
        cov_type="HAC", cov_kwds={"maxlags": 11, "use_correction": True}
    ).tvalues[0] for y in a])
    b = a[:, ::12]
    nt = b.mean(1) / (b.std(1, ddof=1) / np.sqrt(b.shape[1]))
    result = dict(
        status="SYNTHETIC_NULL_DIAGNOSTIC_ONLY",
        simulations=reps, monthly_observations=n,
        overlapping_annual_labels=m, nonoverlap_labels=b.shape[1],
        nominal_two_sided_size=0.05,
        naive_false_positive=float(np.mean(abs(naive) > t.ppf(.975, m - 1))),
        hac_false_positive=float(np.mean(abs(hac) > 1.95996398454)),
        nonoverlap_false_positive=float(np.mean(abs(nt) > t.ppf(.975, b.shape[1] - 1))),
        real_oos_returns=None, formal_policy_changed=False,
    )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
