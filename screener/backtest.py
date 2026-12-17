"""Backtest: ren logikk uten nettverkskall. Brukes av fremovertest og historisk test."""
import numpy as np
import pandas as pd

from .config import CFG
from .metrics import classify, compute_metrics

LAG_DAYS = 90  # regnskap antas kjent 90 dager etter regnskapsårets slutt


# ───────────── punkt for punkt screening ─────────────

def cutoff_slice(df, cutoff):
    """Behold bare kolonner (regnskapsår) med dato på eller før cutoff."""
    if df is None or getattr(df, "empty", True):
        return None
    cols = [c for c in df.columns if pd.Timestamp(c) <= cutoff]
    return df[cols] if cols else None


def split_factor_after(splits, fye):
    """Produkt av splittforhold etter regnskapsårets slutt (Yahoo justerer kurser, ikke aksjeantall)."""
    if splits is None or len(splits) == 0:
        return 1.0
    idx = pd.DatetimeIndex(splits.index)
    if idx.tz is not None:
        idx = idx.tz_localize(None)
    vals = np.asarray(splits.values, dtype=float)
    mask = (idx > pd.Timestamp(fye)) & (vals > 0)
    return float(np.prod(vals[mask])) if mask.any() else 1.0


def shares_at(bs):
    """Nyeste antall aksjer i balansen: (antall, dato for regnskapsår)."""
    if bs is None or "Ordinary Shares Number" not in bs.index:
        return None
    s = pd.to_numeric(bs.loc["Ordinary Shares Number"], errors="coerce")
    s.index = pd.to_datetime(s.index)
    s = s.sort_index(ascending=False).dropna()
    if s.empty or s.iloc[0] <= 0:
        return None
    return float(s.iloc[0]), s.index[0]


def screen_as_of(frames, splits, price, date, cfg=None, lag_days=LAG_DAYS, fx=1.0):
    """Trinn 1 slik det kunne vært regnet ut på 'date' med årsregnskap tilgjengelig da.
    Markedsverdi er anslått som kurs ganger antall aksjer i siste regnskap, splittjustert.
    fx er omregning fra regnskapsvaluta til kursenheten (100 for pence)."""
    cfg = cfg or CFG
    cut = pd.Timestamp(date) - pd.Timedelta(days=lag_days)
    cf = cutoff_slice(frames.get("cf_a"), cut)
    inc = cutoff_slice(frames.get("inc_a"), cut)
    bs = cutoff_slice(frames.get("bs_a"), cut)
    if cf is None or inc is None or bs is None or price is None:
        return None
    sh = shares_at(bs)
    if sh is None:
        return None
    shares, fye = sh
    mcap = price * shares * split_factor_after(splits, fye)
    r = compute_metrics({"marketCap": mcap}, cf, None, inc, None, bs, None, fx=fx, cfg=cfg)
    return classify(r)


# ───────────── kurser og avkastning ─────────────

def trading_day(index, date, after=False):
    """Siste handelsdag på eller før date, eller første handelsdag etter date hvis after."""
    date = pd.Timestamp(date)
    if after:
        later = index[index > date]
        return later[0] if len(later) else None
    earlier = index[index <= date]
    return earlier[-1] if len(earlier) else None


def price_on(series, date, max_stale_days=7):
    s = series.loc[:pd.Timestamp(date)].dropna()
    if s.empty or (pd.Timestamp(date) - s.index[-1]).days > max_stale_days:
        return None
    return float(s.iloc[-1])


def chain_nav(adj, periods):
    """Kjeder verdiutvikling for like vekter i hver periode (kjøp og hold innen perioden).
    periods: [{'start','end','tickers'}], start og end er handelsdager i adj.index.
    Tom liste med aksjer betyr kontanter (0 % avkastning).
    Returnerer (NAV som Series fra 100, liste med periodeavkastning)."""
    nav = 100.0
    parts, per = [], []
    # Børser har ulike fridager. Bruk forrige kjente kurs (maks fem dager) i stedet for å droppe aksjen.
    adj = adj.ffill(limit=5)
    for i, p in enumerate(periods):
        sub = adj.loc[p["start"]:p["end"]]
        tk = [t for t in p["tickers"] if t in sub.columns and pd.notna(sub[t].iloc[0]) and sub[t].iloc[0] > 0]
        if tk:
            s = sub[tk].ffill()
            ew = (s / s.iloc[0]).mean(axis=1)
        else:
            ew = pd.Series(1.0, index=sub.index)
        path = nav * ew
        parts.append(path if i == 0 else path.iloc[1:])
        per.append({"fra": p["start"], "til": p["end"], "n": len(tk), "avk": float(ew.iloc[-1] - 1)})
        nav = float(path.iloc[-1])
    return pd.concat(parts), per


def stats(nav):
    """Nøkkeltall for en NAV serie. CAGR gis bare for minst ett år."""
    tot = nav.iloc[-1] / nav.iloc[0] - 1
    days = (nav.index[-1] - nav.index[0]).days
    cagr = (1 + tot) ** (365.25 / days) - 1 if days >= 365 else None
    dd = float((nav / nav.cummax() - 1).min())
    daily = nav.pct_change().dropna()
    vol = float(daily.std() * np.sqrt(252)) if len(daily) > 20 else None
    return {"total": float(tot), "cagr": None if cagr is None else float(cagr),
            "maks_nedgang": dd, "volatilitet": vol, "dager": int(days)}


def series_out(strat, bench, every=5):
    """Nedsamplet serie til JSON (hver femte handelsdag pluss siste)."""
    idx = strat.index
    keep = list(range(0, len(idx), every))
    if keep[-1] != len(idx) - 1:
        keep.append(len(idx) - 1)
    return [{"d": idx[i].strftime("%Y-%m-%d"), "strategi": round(float(strat.iloc[i]), 2),
             "spy": round(float(bench.reindex(idx).ffill().iloc[i]), 2)} for i in keep]


def run_periods(adj, periods, bench="SPY"):
    """Strategi og referanse over samme perioder. Returnerer (strat, spy, strat_per, spy_per)."""
    sp_periods = [dict(p, tickers=[bench]) for p in periods]
    s, sp = chain_nav(adj, periods)
    b, bp = chain_nav(adj, sp_periods)
    return s, b, sp, bp


# ───────────── valuta ─────────────

MINOR_TO_MAJOR = {"GBp": ("GBP", 100.0), "GBX": ("GBP", 100.0)}


def fx_ticker(cur):
    """Yahoo-symbol for enheter av valutaen per euro, for eksempel EURNOK=X."""
    return f"EUR{cur}=X"


def major_currencies(currencies):
    """Hovedenheter (uten euro) som trenger kurs mot euro."""
    out = set()
    for c in currencies:
        if not c:
            continue
        c = MINOR_TO_MAJOR.get(c, (c, 1.0))[0]
        if c != "EUR":
            out.add(c)
    return sorted(out)


def currencies_needed(cur_by_ticker):
    return major_currencies(cur_by_ticker.values())


def fx_multiplier(fx, fin, cur, date):
    """Multiplikator som gjør beløp i regnskapsvaluta om til kursenheten (pence regnes med) per date.
    fx har kolonner som EURNOK=X (enheter per euro). None hvis kurs mangler."""
    if not fin or not cur:
        return None
    cur_major, mult = MINOR_TO_MAJOR.get(cur, (cur, 1.0))
    if fin == cur_major:
        return mult

    def rate(c):
        if c == "EUR":
            return 1.0
        col = fx_ticker(c)
        if col not in fx.columns:
            return None
        s = fx[col].loc[:pd.Timestamp(date)].dropna()
        return float(s.iloc[-1]) if len(s) else None
    rf, rm = rate(fin), rate(cur_major)
    if rf is None or rm is None or rf <= 0:
        return None
    return rm / rf * mult


def to_eur(adj, cur_by_ticker, fx):
    """Regner kurser i lokal valuta om til euro. fx har kolonner som EURNOK=X (enheter per euro).
    Kolonner uten kjent valuta, og kolonner som allerede er i euro (som fondet), beholdes.
    Manglende kurs gir NaN slik at aksjen faller ut i stedet for å regnes feil."""
    out = adj.copy()
    for t in adj.columns:
        cur = cur_by_ticker.get(t)
        if cur is None or cur == "EUR":
            continue
        cur, div = MINOR_TO_MAJOR.get(cur, (cur, 1.0))
        col = fx_ticker(cur)
        if cur == "EUR":
            out[t] = adj[t] / div
        elif col in fx.columns:
            rate = fx[col].reindex(adj.index).ffill()
            out[t] = adj[t] / div / rate
        else:
            out[t] = np.nan
    return out


def pick_benchmark(adj, candidates, start):
    """Første kandidat som har kurs ved startdatoen."""
    for c in candidates:
        if c in adj.columns and adj[c].loc[:pd.Timestamp(start)].dropna().shape[0] > 0:
            return c
    return None
