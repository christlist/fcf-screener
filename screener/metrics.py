"""Beregning av nøkkeltall fra yfinance-tabeller. Ren logikk uten nettverkskall."""
import math

import numpy as np
import pandas as pd

from .config import CFG


# ───────────── hjelpefunksjoner ─────────────

def _norm(df):
    """Sorter kolonner (datoer) med nyeste først. None hvis tom."""
    if df is None or getattr(df, "empty", True):
        return None
    try:
        return df.sort_index(axis=1, ascending=False)
    except Exception:
        return df


def _row(df, *names):
    """Eksakt radnavn, første treff. Aldri delstrengsøk."""
    df = _norm(df)
    if df is None:
        return None
    for n in names:
        if n in df.index:
            return pd.to_numeric(df.loc[n], errors="coerce")
    return None


def _num(x):
    try:
        if x is None or pd.isna(x):
            return None
        return float(x)
    except Exception:
        return None


def ttm(q, a):
    """Sum av siste 4 kvartaler hvis alle finnes, ellers siste regnskapsår."""
    if q is not None:
        v = q.iloc[:4]
        if len(v) == 4 and v.notna().all():
            return float(v.sum()), "TTM"
    if a is not None and len(a) and pd.notna(a.iloc[0]):
        return float(a.iloc[0]), "FY"
    return None, None


def _abs(s):
    return None if s is None else s.abs()


def latest(a):
    if a is not None and len(a) and pd.notna(a.iloc[0]):
        return float(a.iloc[0])
    return None


def fcf_series(cf):
    """Fri kontantstrøm per periode: driftskontantstrøm minus investeringer i anleggsmidler.
    Bruker eksakte radnavn. 'Free Cash Flow'-raden brukes bare som reserve."""
    ocf = _row(cf, "Operating Cash Flow", "Cash Flow From Continuing Operating Activities")
    cap = _row(cf, "Capital Expenditure", "Purchase Of PPE")
    if ocf is not None and cap is not None:
        return ocf - cap.abs()
    return _row(cf, "Free Cash Flow")


def sbc_series(cf):
    return _row(cf, "Stock Based Compensation")


def tax_rate(inc_q, inc_a, cfg):
    tp, _ = ttm(_row(inc_q, "Tax Provision"), _row(inc_a, "Tax Provision"))
    pt, _ = ttm(_row(inc_q, "Pretax Income"), _row(inc_a, "Pretax Income"))
    if tp is not None and pt is not None and pt > 0:
        return min(max(tp / pt, cfg["TAX_RATE_MIN"]), cfg["TAX_RATE_MAX"]), False
    return cfg["DEFAULT_TAX_RATE"], True


def invested_capital(bs):
    """Gjeld + egenkapital (inkl. minoritet) minus kontanter, per balansedato, nyeste først."""
    bs = _norm(bs)
    if bs is None:
        return []
    debt = _row(bs, "Total Debt")
    eq = _row(bs, "Total Equity Gross Minority Interest", "Stockholders Equity")
    cash = _row(bs, "Cash Cash Equivalents And Short Term Investments", "Cash And Cash Equivalents")
    if debt is None or eq is None or cash is None:
        return []
    ic = debt + eq - cash
    return [float(v) for v in ic.iloc[:2] if pd.notna(v)]


def cagr_point(series):
    """Punkt til punkt CAGR. series: nyeste først, minst 4 verdier."""
    now, then = series[0], series[3]
    if now > 0 and then > 0:
        return ((now / then) ** (1 / 3) - 1) * 100
    return None


def cagr_trend(series):
    """Log lineær trend over 4 år, uttrykt som årlig vekst. Krever positive verdier."""
    v = np.array(series[:4][::-1], dtype=float)
    if not (v > 0).all():
        return None
    slope = np.polyfit(np.arange(4), np.log(v), 1)[0]
    return (math.exp(slope) - 1) * 100


# ───────────── hovedfunksjon ─────────────

def compute_metrics(info, cf_a, cf_q, inc_a, inc_q, bs_a, bs_q, fx=1.0, cfg=None):
    """Returnerer dict med nøkkeltall, pass-flagg (True/False/None for mangler) og notater."""
    cfg = cfg or CFG
    notes = []
    r = {}

    mcap = _num(info.get("marketCap"))
    r["market_cap"] = mcap

    # ── FCF og SBC ──
    f_a, f_q = fcf_series(cf_a), fcf_series(cf_q)
    s_a, s_q = sbc_series(cf_a), sbc_series(cf_q)
    fcf, basis = ttm(f_q, f_a)
    sbc, _ = ttm(s_q, s_a)
    if fcf is not None and sbc is None:
        notes.append("SBC mangler, behandlet som 0")
    sbc_used = sbc or 0.0
    r["fcf"] = fcf
    r["sbc"] = sbc
    r["fcf_basis"] = basis
    r["fcf_adj"] = fcf - sbc_used if fcf is not None else None
    fcf_f = r["fcf_adj"] if cfg["USE_SBC_ADJUSTED"] else fcf

    # ── FCF yield (valutajustert) ──
    r["fcf_yield_pct"] = (fcf_f * fx / mcap * 100) if (fcf_f is not None and mcap) else None
    r["fcf_yield_reported_pct"] = (fcf * fx / mcap * 100) if (fcf is not None and mcap) else None

    # ── FCF / resultat ──
    ni, _ = ttm(_row(inc_q, "Net Income Common Stockholders", "Net Income"),
                _row(inc_a, "Net Income Common Stockholders", "Net Income"))
    r["net_income"] = ni
    r["fcf_ni_ratio"] = None
    if ni is not None and fcf_f is not None:
        if ni > 0:
            r["fcf_ni_ratio"] = fcf_f / ni
        else:
            notes.append("Negativt resultat")

    # ── ROIC ──
    ebit, _ = ttm(_row(inc_q, "EBIT", "Operating Income"), _row(inc_a, "EBIT", "Operating Income"))
    tr, tax_default = tax_rate(inc_q, inc_a, cfg)
    ics = invested_capital(bs_a)
    r["roic_pct"] = None
    r["pass_roic"] = None
    if ebit is not None and ics:
        nopat = ebit * (1 - tr)
        ic = sum(ics) / len(ics)
        if ic > 0:
            r["roic_pct"] = nopat / ic * 100
            r["pass_roic"] = r["roic_pct"] >= cfg["ROIC_MIN_PCT"]
        elif nopat > 0:
            notes.append("ROIC n/m: negativ investert kapital")
            r["pass_roic"] = bool(cfg["ROIC_NEG_IC_PASS"])
        else:
            r["pass_roic"] = False
        if tax_default:
            notes.append("Skattesats satt til standard")

    # ── Netto gjeld / EBITDA ──
    bsq = _norm(bs_q) if _norm(bs_q) is not None else _norm(bs_a)
    debt = latest(_row(bsq, "Total Debt"))
    cash = latest(_row(bsq, "Cash Cash Equivalents And Short Term Investments", "Cash And Cash Equivalents"))
    leases = latest(_row(bsq, "Capital Lease Obligations")) or 0.0
    ebitda, _ = ttm(_row(inc_q, "EBITDA", "Normalized EBITDA"), _row(inc_a, "EBITDA", "Normalized EBITDA"))
    r["net_debt"] = None
    r["net_debt_ebitda"] = None
    r["pass_debt"] = None
    if debt is not None and cash is not None:
        nd = debt - (leases if cfg["NET_DEBT_EXCLUDE_LEASES"] else 0.0) - cash
        r["net_debt"] = nd
        if ebitda is not None:
            if ebitda > 0:
                r["net_debt_ebitda"] = nd / ebitda
                r["pass_debt"] = r["net_debt_ebitda"] < cfg["NET_DEBT_EBITDA_MAX"]
            elif nd <= 0:
                notes.append("Netto kontanter, EBITDA ikke positiv")
                r["pass_debt"] = True
            else:
                notes.append("Negativ EBITDA med netto gjeld")
                r["pass_debt"] = False

    # ── FCF vekst 3 år ──
    r["fcf_cagr_3y_pct"] = None
    r["fcf_cagr_trend_pct"] = None
    r["pass_cagr"] = None
    if f_a is not None:
        a = f_a.iloc[:4]
        if cfg["USE_SBC_ADJUSTED"] and s_a is not None:
            a = a - s_a.reindex(a.index).fillna(0)
        vals = list(a.values)
        if len(vals) >= 4 and not any(pd.isna(v) for v in vals):
            p = cagr_point(vals)
            t = cagr_trend(vals)
            r["fcf_cagr_3y_pct"], r["fcf_cagr_trend_pct"] = p, t
            thr = cfg["FCF_CAGR_3Y_MIN_PCT"]
            if p is None:
                notes.append("FCF ikke positiv i endepunkt")
                r["pass_cagr"] = False
            else:
                ok = p >= thr
                if cfg["CAGR_REQUIRE_ROBUST"]:
                    ok = ok and (t is not None and t >= thr)
                r["pass_cagr"] = bool(ok)

    # ── CapEx / omsetning (informativt) ──
    capex, _ = ttm(_abs(_row(cf_q, "Capital Expenditure")), _abs(_row(cf_a, "Capital Expenditure")))
    rev, _ = ttm(_row(inc_q, "Total Revenue"), _row(inc_a, "Total Revenue"))
    r["capex_to_revenue_pct"] = (capex / rev * 100) if (capex is not None and rev) else None

    # ── Pass flagg (True/False, None = mangler data) ──
    def thr_pass(val, fn):
        return None if val is None else bool(fn(val))

    r["pass_fcf_yield"] = thr_pass(r["fcf_yield_pct"], lambda v: v >= cfg["FCF_YIELD_MIN_PCT"])
    if r["fcf_ni_ratio"] is not None:
        r["pass_fcf_ni"] = r["fcf_ni_ratio"] >= cfg["FCF_NI_RATIO_MIN"]
    elif ni is not None and ni <= 0 and fcf_f is not None:
        r["pass_fcf_ni"] = False
    else:
        r["pass_fcf_ni"] = None

    r["notes"] = "; ".join(notes)
    return r


def classify(r):
    """Legger til samlescore og trinnresultat."""
    q = ["pass_fcf_yield", "pass_fcf_ni", "pass_roic", "pass_debt"]
    flags = [r.get(k) for k in q]
    r["q_score"] = sum(1 for f in flags if f is True)
    r["n_missing"] = sum(1 for f in flags + [r.get("pass_cagr")] if f is None)
    r["pass_trinn1"] = all(f is True for f in flags)
    r["pass_trinn2"] = bool(r["pass_trinn1"] and r.get("pass_cagr") is True)
    return r
