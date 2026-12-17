"""Grov historisk test av trinn 1 med årlig rebalansering. Indikativ, se metodeteksten.
USA mot SPY. Europa mot STOXX 600, alle kurser regnet om til euro."""
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import yfinance as yf

from .backtest import (LAG_DAYS, fx_multiplier, fx_ticker, major_currencies, pick_benchmark, price_on,
                       run_periods, screen_as_of, series_out, stats, to_eur, trading_day)
from .config import CFG
from .prices import download_prices
from .run import with_retry

ROOT = Path(__file__).resolve().parent.parent
DATES = ["2023-04-03", "2024-04-01", "2025-04-01", "2026-04-01"]
REGIONS = {
    "usa": dict(out="historisk.json", label="SPY", bench=["SPY"], eur=False, ifrs=False),
    "europa": dict(out="historisk_europa.json", label="STOXX 600", bench=["EXSA.DE", "XSX6.DE", "MEUD.PA"],
                   eur=True, ifrs=True),
}


def fetch_frames(ticker):
    t = yf.Ticker(ticker)
    fr = with_retry(lambda: dict(cf_a=t.cashflow, inc_a=t.income_stmt, bs_a=t.balance_sheet), CFG["RETRIES"])
    try:
        sp = with_retry(lambda: t.splits, CFG["RETRIES"])
    except Exception:
        sp = None
    return fr, sp


def select_rows(rows, region):
    ok = [r for r in rows if r.get("status") == "OK"]
    if region == "usa":
        # bare der regnskaps og handelsvaluta er like, så kurs og regnskap kan sammenlignes direkte
        return [r for r in ok if (r.get("region") or "USA") == "USA" and r.get("fx") == 1.0]
    return [r for r in ok if r.get("region") in ("Norden", "Europa") and r.get("currency") and r.get("fin_currency")]


def run_region(region):
    cfg = REGIONS[region]
    data = json.loads((ROOT / "docs" / "data.json").read_text(encoding="utf-8"))
    rows = select_rows(data["rader"], region)
    tickers = [r["ticker"] for r in rows]
    cur = {r["ticker"]: r["currency"] for r in rows if r.get("currency")}
    fin = {r["ticker"]: r.get("fin_currency") for r in rows}
    print(f"{region}: {len(tickers)} selskaper", flush=True)
    if not tickers:
        print(f"{region}: ingen selskaper med nødvendige data ennå", file=sys.stderr)
        return 1

    frames = {}
    for i, tk in enumerate(tickers, 1):
        try:
            frames[tk] = fetch_frames(tk)
        except Exception as e:
            print(f"{tk}: {str(e)[:60]}", flush=True)
        if i % 25 == 0:
            print(f"[{i}/{len(tickers)}]", flush=True)
        time.sleep(CFG["SLEEP_SECONDS"])
    if len(frames) < CFG["MIN_SUCCESS_RATIO"] * len(tickers):
        print("For få selskaper hentet. Avbryter.", file=sys.stderr)
        return 1

    close, adj = download_prices(list(frames) + cfg["bench"], start="2023-03-01")
    fx = pd.DataFrame()
    if cfg["eur"]:
        needed = major_currencies(list(cur.values()) + list(fin.values()))
        fx = download_prices([fx_ticker(c) for c in needed], start="2023-03-01")[1] if needed else fx
        adj = to_eur(adj, cur, fx)
    starts = [trading_day(adj.index, d) for d in DATES]
    bench = pick_benchmark(adj, cfg["bench"], starts[0])
    if bench is None:
        raise RuntimeError("Referanse mangler")
    last = adj.index[-1]
    scfg = dict(CFG, NET_DEBT_EXCLUDE_LEASES=False) if cfg["ifrs"] else CFG

    periods, dekning, valg = [], [], []
    for k, st in enumerate(starts):
        picked, n_data = [], 0
        for tk, (fr, sp) in frames.items():
            if tk not in close.columns:
                continue
            px = price_on(close[tk], st)
            m = 1.0 if not cfg["eur"] else fx_multiplier(fx, fin.get(tk), cur.get(tk), st)
            if px is None or m is None:
                continue
            r = screen_as_of(fr, sp, px, st, cfg=scfg, fx=m)
            if r is None:
                continue
            n_data += 1
            if r["pass_trinn1"]:
                picked.append(tk)
        end = starts[k + 1] if k + 1 < len(starts) else last
        periods.append({"start": st, "end": end, "tickers": picked})
        dekning.append({"dato": st.strftime("%Y-%m-%d"), "med_data": n_data, "valgt": len(picked)})
        valg.append({"dato": st.strftime("%Y-%m-%d"), "tickers": sorted(picked)})
        print(f"{st.date()}: {n_data} med data, {len(picked)} valgt", flush=True)

    strat, b, sp_, bp_ = run_periods(adj, periods, bench=bench)
    out = {
        "oppdatert": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "status": "ok", "referanse": cfg["label"], "referanse_ticker": bench,
        "valuta": "EUR" if cfg["eur"] else "USD",
        "metode": {"filter": "Trinn 1 (FCF yield, FCF/resultat, ROIC, netto gjeld/EBITDA)",
                   "datoer": DATES, "lag_dager": LAG_DAYS, "rebalansering": "årlig, like vekter",
                   "til": last.strftime("%Y-%m-%d")},
        "serie": series_out(strat, b, every=5),
        "perioder": [{"fra": a["fra"].strftime("%Y-%m-%d"), "til": a["til"].strftime("%Y-%m-%d"), "n": a["n"],
                      "strategi": round(a["avk"], 4), "spy": round(c["avk"], 4)} for a, c in zip(sp_, bp_)],
        "statistikk": {"strategi": stats(strat), "spy": stats(b)},
        "dekning": dekning, "utvalg": valg,
    }
    (ROOT / "docs" / cfg["out"]).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{region}: ferdig, referanse {bench}")
    return 0


def main(argv=None):
    names = (argv or sys.argv[1:]) or list(REGIONS)
    code = 0
    for n in names:
        if (ROOT / "docs" / REGIONS[n]["out"]).exists():
            print(f"{n}: finnes allerede")
            continue
        try:
            code |= run_region(n)
        except Exception as e:
            print(f"{n}: FEIL {str(e)[:120]}", file=sys.stderr)
            code = 1
    return code


if __name__ == "__main__":
    sys.exit(main())
