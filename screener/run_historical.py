"""Grov historisk test av trinn 1 med årlig rebalansering, mot SPY. Indikativ, se metodeteksten."""
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import yfinance as yf

from .backtest import LAG_DAYS, price_on, run_periods, screen_as_of, series_out, stats, trading_day
from .config import CFG
from .prices import download_prices
from .run import with_retry

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "historisk.json"
DATES = ["2023-04-03", "2024-04-01", "2025-04-01", "2026-04-01"]


def fetch_frames(ticker):
    t = yf.Ticker(ticker)
    fr = with_retry(lambda: dict(cf_a=t.cashflow, inc_a=t.income_stmt, bs_a=t.balance_sheet), CFG["RETRIES"])
    try:
        sp = with_retry(lambda: t.splits, CFG["RETRIES"])
    except Exception:
        sp = None
    return fr, sp


def main():
    data = json.loads((ROOT / "docs" / "data.json").read_text(encoding="utf-8"))
    # Bare selskaper der regnskaps og handelsvaluta er like, så kurs og regnskap kan sammenlignes direkte
    tickers = [r["ticker"] for r in data["rader"] if r.get("status") == "OK" and r.get("fx") == 1.0
               and (r.get("region") or "USA") == "USA"]
    print(f"Univers: {len(tickers)} selskaper", flush=True)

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

    close, adj = download_prices(list(frames) + ["SPY"], start="2023-03-01")
    if "SPY" not in adj.columns:
        raise RuntimeError("SPY mangler")
    last = adj.index[-1]

    periods, dekning, valg = [], [], []
    starts = [trading_day(adj.index, d) for d in DATES]
    for k, (d, st) in enumerate(zip(DATES, starts)):
        picked, n_data = [], 0
        for tk, (fr, sp) in frames.items():
            if tk not in close.columns:
                continue
            px = price_on(close[tk], st)
            r = screen_as_of(fr, sp, px, st)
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

    strat, bench, sp_, bp_ = run_periods(adj, periods)
    out = {
        "oppdatert": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "status": "ok",
        "metode": {"filter": "Trinn 1 (FCF yield, FCF/resultat, ROIC, netto gjeld/EBITDA)",
                   "datoer": DATES, "lag_dager": LAG_DAYS, "rebalansering": "årlig, like vekter",
                   "til": last.strftime("%Y-%m-%d")},
        "serie": series_out(strat, bench, every=5),
        "perioder": [{"fra": a["fra"].strftime("%Y-%m-%d"), "til": a["til"].strftime("%Y-%m-%d"), "n": a["n"],
                      "strategi": round(a["avk"], 4), "spy": round(b["avk"], 4)} for a, b in zip(sp_, bp_)],
        "statistikk": {"strategi": stats(strat), "spy": stats(bench)},
        "dekning": dekning, "utvalg": valg,
    }
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("Ferdig")
    return 0


if __name__ == "__main__":
    sys.exit(main())
