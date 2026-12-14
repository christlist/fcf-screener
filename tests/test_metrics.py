"""Enhetstester med små konstruerte tabeller. Tallene brukes kun for å teste logikk."""
import numpy as np
import pandas as pd

from screener.config import CFG
from screener.metrics import cagr_point, cagr_trend, classify, compute_metrics, fcf_series

A_DATES = pd.to_datetime(["2025-12-31", "2024-12-31", "2023-12-31", "2022-12-31"])
Q_DATES = pd.to_datetime(["2026-03-31", "2025-12-31", "2025-09-30", "2025-06-30", "2025-03-31"])


def frame(rows, dates):
    return pd.DataFrame({d: [rows[k][i] for k in rows] for i, d in enumerate(dates)}, index=list(rows)).astype(float)


def base(**over):
    cfg = dict(CFG, **over)
    cf_a = frame({
        "Free Cash Flow": [999] * 4,  # skal ikke brukes når OCF og capex finnes
        "Repurchase Of Capital Stock": [-500] * 4,  # kapital i navnet, skal ignoreres
        "Operating Cash Flow": [200, 170, 150, 120],
        "Capital Expenditure": [-20, -20, -20, -20],
        "Stock Based Compensation": [30, 25, 20, 15],
    }, A_DATES)
    inc_a = frame({
        "Net Income": [100, 90, 80, 70], "EBIT": [120, 100, 90, 80], "EBITDA": [140, 120, 110, 100],
        "Tax Provision": [24, 20, 18, 16], "Pretax Income": [120, 100, 90, 80], "Total Revenue": [1000] * 4,
    }, A_DATES)
    bs_a = frame({
        "Total Debt": [100, 100, 100, 100], "Total Equity Gross Minority Interest": [400, 380, 360, 340],
        "Cash Cash Equivalents And Short Term Investments": [50, 50, 50, 50],
        "Capital Lease Obligations": [30, 30, 30, 30],
    }, A_DATES)
    return dict(info={"marketCap": 2000}, cf_a=cf_a, cf_q=None, inc_a=inc_a, inc_q=None,
                bs_a=bs_a, bs_q=None, fx=1.0, cfg=cfg)


def test_fcf_uses_exact_rows_not_capital_substring():
    k = base()
    s = fcf_series(k["cf_a"])
    assert list(s.values) == [180, 150, 130, 100]


def test_fcf_yield_sbc_adjusted_and_reported():
    r = compute_metrics(**base())
    assert r["fcf"] == 180 and r["fcf_adj"] == 150
    assert abs(r["fcf_yield_pct"] - 7.5) < 1e-9          # (180 - 30) / 2000
    assert abs(r["fcf_yield_reported_pct"] - 9.0) < 1e-9


def test_fx_scales_yield_only():
    k = base()
    k["fx"] = 2.0
    r = compute_metrics(**k)
    assert abs(r["fcf_yield_pct"] - 15.0) < 1e-9
    assert abs(r["fcf_ni_ratio"] - 1.5) < 1e-9


def test_negative_net_income_fails_fcf_ni():
    k = base()
    k["inc_a"].loc["Net Income"] = [-50, -40, -30, -20]
    r = compute_metrics(**k)
    assert r["fcf_ni_ratio"] is None and r["pass_fcf_ni"] is False


def test_roic_average_invested_capital():
    r = compute_metrics(**base())
    nopat = 120 * (1 - 0.2)
    ic = ((100 + 400 - 50) + (100 + 380 - 50)) / 2
    assert abs(r["roic_pct"] - nopat / ic * 100) < 1e-9


def test_negative_invested_capital_is_flagged_pass():
    k = base()
    k["bs_a"].loc["Total Equity Gross Minority Interest"] = [-200] * 4
    r = compute_metrics(**k)
    assert r["roic_pct"] is None and r["pass_roic"] is True and "n/m" in r["notes"]
    k["cfg"]["ROIC_NEG_IC_PASS"] = False
    assert compute_metrics(**k)["pass_roic"] is False


def test_net_debt_excludes_leases():
    r = compute_metrics(**base())
    assert r["net_debt"] == 100 - 30 - 50
    assert abs(r["net_debt_ebitda"] - 20 / 140) < 1e-9 and r["pass_debt"] is True


def test_negative_ebitda_with_net_cash_passes_with_note():
    k = base()
    k["inc_a"].loc["EBITDA"] = [-10, -5, 0, 5]
    k["bs_a"].loc["Cash Cash Equivalents And Short Term Investments"] = [500] * 4
    r = compute_metrics(**k)
    assert r["pass_debt"] is True and "Netto kontanter" in r["notes"]


def test_cagr_missing_year_is_missing_not_shifted():
    k = base()
    k["cf_a"].loc["Operating Cash Flow"] = [200, np.nan, 150, 120]
    r = compute_metrics(**k)
    assert r["pass_cagr"] is None


def test_cagr_point_and_trend():
    assert abs(cagr_point([133.1, 121, 110, 100]) - 10.0) < 1e-6
    assert abs(cagr_trend([133.1, 121, 110, 100]) - 10.0) < 1e-6
    assert cagr_point([10, 5, 5, -1]) is None
    assert cagr_trend([10, 5, 5, -1]) is None


def test_cagr_robust_rejects_noisy_endpoints():
    # Høy endepunktsvekst, men flat trend
    assert cagr_point([90, 100, 100, 70]) > 8
    assert cagr_trend([90, 100, 100, 70]) < 8


def test_ttm_uses_four_quarters_and_falls_back_to_year():
    k = base()
    k["cf_q"] = frame({
        "Operating Cash Flow": [60, 55, 50, 45, 40], "Capital Expenditure": [-5] * 5,
        "Stock Based Compensation": [8] * 5,
    }, Q_DATES)
    r = compute_metrics(**k)
    assert r["fcf_basis"] == "TTM" and r["fcf"] == (60 + 55 + 50 + 45) - 20
    k["cf_q"].iloc[:, 3] = np.nan  # mangler et kvartal
    assert compute_metrics(**k)["fcf_basis"] == "FY"


def test_classify_counts_missing_and_steps():
    r = classify(compute_metrics(**base()))
    assert r["pass_trinn1"] is True
    assert r["pass_cagr"] is True and r["pass_trinn2"] is True
    assert r["n_missing"] == 0
    r2 = classify(compute_metrics(info={}, cf_a=None, cf_q=None, inc_a=None, inc_q=None, bs_a=None, bs_q=None))
    assert r2["pass_trinn1"] is False and r2["n_missing"] == 5
