"""Tester med konstruerte kurser og regnskap. Tallene brukes bare for å teste logikk."""
import numpy as np
import pandas as pd

from screener.backtest import (chain_nav, cutoff_slice, price_on, run_periods, screen_as_of,
                               shares_at, split_factor_after, stats, trading_day)
from tests.test_metrics import A_DATES, base, frame

IDX = pd.bdate_range("2024-01-01", periods=10)


def prices(**cols):
    return pd.DataFrame(cols, index=IDX, dtype=float)


def test_chain_nav_equal_weight_and_chaining():
    adj = prices(A=np.linspace(100, 110, 10), B=np.linspace(100, 90, 10), SPY=[100] * 10)
    per = [{"start": IDX[0], "end": IDX[4], "tickers": ["A", "B"]},
           {"start": IDX[4], "end": IDX[9], "tickers": ["A"]}]
    nav, rets = chain_nav(adj, per)
    a4, b4 = adj["A"].iloc[4] / 100, adj["B"].iloc[4] / 100
    assert abs(rets[0]["avk"] - ((a4 + b4) / 2 - 1)) < 1e-12
    expected = 100 * ((a4 + b4) / 2) * (adj["A"].iloc[9] / adj["A"].iloc[4])
    assert abs(nav.iloc[-1] - expected) < 1e-9
    assert nav.index.is_unique and len(nav) == 10


def test_empty_list_is_cash():
    adj = prices(A=np.linspace(100, 110, 10), SPY=np.linspace(100, 120, 10))
    nav, rets = chain_nav(adj, [{"start": IDX[0], "end": IDX[9], "tickers": []}])
    assert nav.iloc[-1] == 100 and rets[0]["n"] == 0


def test_run_periods_benchmark_matches_spy():
    adj = prices(A=np.linspace(100, 150, 10), SPY=np.linspace(100, 120, 10))
    s, b, sp, bp = run_periods(adj, [{"start": IDX[0], "end": IDX[9], "tickers": ["A"]}])
    assert abs(b.iloc[-1] - 120) < 1e-9 and abs(s.iloc[-1] - 150) < 1e-9


def test_stats_total_drawdown_and_short_cagr():
    nav = pd.Series([100, 120, 90, 110], index=pd.bdate_range("2024-01-01", periods=4))
    st = stats(nav)
    assert abs(st["total"] - 0.10) < 1e-12 and abs(st["maks_nedgang"] - (-0.25)) < 1e-12
    assert st["cagr"] is None


def test_trading_day_rules():
    assert trading_day(IDX, IDX[4] + pd.Timedelta(days=1)) == IDX[4]  # lørdag
    assert trading_day(IDX, IDX[3], after=True) == IDX[4]
    assert trading_day(IDX, IDX[-1], after=True) is None


def test_price_on_rejects_stale():
    s = pd.Series([1.0, 2.0], index=pd.to_datetime(["2024-01-02", "2024-01-03"]))
    assert price_on(s, "2024-01-04") == 2.0
    assert price_on(s, "2024-03-01") is None


def test_cutoff_slice_keeps_only_known_years():
    k = base()
    cut = pd.Timestamp("2024-06-30")
    cf = cutoff_slice(k["cf_a"], cut)
    assert list(pd.to_datetime(cf.columns)) == [pd.Timestamp("2023-12-31"), pd.Timestamp("2022-12-31")]
    assert cutoff_slice(k["cf_a"], pd.Timestamp("2020-01-01")) is None


def test_split_factor_only_counts_later_splits():
    sp = pd.Series([2.0, 3.0], index=pd.to_datetime(["2022-06-01", "2024-06-01"]).tz_localize("America/New_York"))
    assert split_factor_after(sp, pd.Timestamp("2023-12-31")) == 3.0
    assert split_factor_after(sp, pd.Timestamp("2021-12-31")) == 6.0
    assert split_factor_after(None, pd.Timestamp("2021-12-31")) == 1.0


def hist_frames():
    k = base()
    k["bs_a"].loc["Ordinary Shares Number"] = [10.0, 10.0, 10.0, 10.0]
    return dict(cf_a=k["cf_a"], inc_a=k["inc_a"], bs_a=k["bs_a"])


def test_screen_as_of_uses_only_known_data_and_split_adjusted_cap():
    fr = hist_frames()
    # Dato 2024-06-30: kjente år er 2023 og 2022. FCF 2023 = 150 - 20 = 130, minus SBC 20 = 110.
    r = screen_as_of(fr, None, 200.0, "2024-06-30")
    assert abs(r["market_cap"] - 2000.0) < 1e-9
    assert abs(r["fcf_yield_pct"] - 110 / 2000 * 100) < 1e-9
    sp = pd.Series([2.0], index=pd.to_datetime(["2024-03-01"]))
    r2 = screen_as_of(fr, sp, 200.0, "2024-06-30")
    assert abs(r2["market_cap"] - 4000.0) < 1e-9


def test_screen_as_of_no_data_before_first_report():
    assert screen_as_of(hist_frames(), None, 100.0, "2022-06-30") is None
    assert shares_at(None) is None


def test_to_eur_converts_by_currency_and_pence():
    from screener.backtest import currencies_needed, pick_benchmark, to_eur
    adj = prices(NO=[110.0] * 10, UK=[2000.0] * 10, EU=[50.0] * 10, BM=[100.0] * 10)
    fx = pd.DataFrame({"EURNOK=X": [11.0] * 10, "EURGBP=X": [0.8] * 10}, index=IDX)
    cur = {"NO": "NOK", "UK": "GBp", "EU": "EUR"}
    out = to_eur(adj, cur, fx)
    assert abs(out["NO"].iloc[0] - 10.0) < 1e-12              # 110 NOK / 11 = 10 EUR
    assert abs(out["UK"].iloc[0] - 25.0) < 1e-12              # 2000 pence = 20 GBP / 0.8 = 25 EUR
    assert out["EU"].iloc[0] == 50.0 and out["BM"].iloc[0] == 100.0
    assert currencies_needed(cur) == ["GBP", "NOK"]
    cur["SE"] = "SEK"
    adj["SE"] = 1.0
    assert to_eur(adj, cur, fx)["SE"].isna().all()           # mangler kurs, aksjen faller ut
    assert pick_benchmark(adj, ["XXX", "BM"], IDX[0]) == "BM"
    assert pick_benchmark(adj, ["XXX"], IDX[0]) is None


def test_screen_as_of_fx_for_pence():
    r = screen_as_of(hist_frames(), None, 200.0, "2024-06-30", fx=100.0)
    assert abs(r["fcf_yield_pct"] - 110 * 100 / 2000 * 100) < 1e-9


def test_fx_multiplier_cross_rates_and_pence():
    from screener.backtest import fx_multiplier
    fx = pd.DataFrame({"EURUSD=X": [1.25] * 10, "EURGBP=X": [0.8] * 10, "EURNOK=X": [10.0] * 10}, index=IDX)
    d = IDX[5]
    assert fx_multiplier(fx, "GBP", "GBp", d) == 100.0
    assert fx_multiplier(fx, "NOK", "NOK", d) == 1.0
    assert abs(fx_multiplier(fx, "USD", "GBP", d) - 0.8 / 1.25) < 1e-12          # 1 USD i pund
    assert abs(fx_multiplier(fx, "USD", "GBp", d) - 0.8 / 1.25 * 100) < 1e-9     # i pence
    assert abs(fx_multiplier(fx, "EUR", "NOK", d) - 10.0) < 1e-12
    assert fx_multiplier(fx, "SEK", "NOK", d) is None
    assert fx_multiplier(fx, None, "NOK", d) is None
    assert fx_multiplier(fx, "USD", "GBP", IDX[0] - pd.Timedelta(days=30)) is None


def test_select_rows_by_region():
    from screener.run_historical import select_rows
    rows = [dict(ticker="A", status="OK", region="USA", fx=1.0),
            dict(ticker="B", status="OK", region="USA", fx=0.9),
            dict(ticker="C", status="OK", region="Europa", currency="GBp", fin_currency="USD"),
            dict(ticker="D", status="OK", region="Norden", currency="NOK"),
            dict(ticker="E", status="Feil", region="Europa", currency="EUR", fin_currency="EUR")]
    assert [r["ticker"] for r in select_rows(rows, "usa")] == ["A"]
    assert [r["ticker"] for r in select_rows(rows, "europa")] == ["C"]


def test_start_price_uses_previous_close_on_exchange_holiday():
    a = np.linspace(100, 110, 10)
    b = np.linspace(100, 120, 10)
    b[4] = np.nan                                  # børsen var stengt på startdagen
    adj = prices(A=a, B=b, SPY=[100] * 10)
    nav, rets = chain_nav(adj, [{"start": IDX[4], "end": IDX[9], "tickers": ["A", "B"]}])
    assert rets[0]["n"] == 2                       # B skal ikke droppes
    b4 = b[3]                                      # forrige kjente kurs
    assert abs(rets[0]["avk"] - ((a[9] / a[4] + b[9] / b4) / 2 - 1)) < 1e-12
    adj2 = prices(A=a, B=[np.nan] * 10, SPY=[100] * 10)   # aldri kurs: droppes fortsatt
    assert chain_nav(adj2, [{"start": IDX[4], "end": IDX[9], "tickers": ["A", "B"]}])[1][0]["n"] == 1
