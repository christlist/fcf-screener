"""Fremovertest: hver ukes liste over beståtte selskaper følges fremover mot en referanse.
USA mot SPY (USD). Europa mot STOXX 600 (iShares-fond, EUR), alle kurser regnet om til euro."""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from .backtest import (major_currencies, fx_ticker, pick_benchmark, run_periods, series_out, stats,
                       to_eur, trading_day)
from .prices import download_prices

ROOT = Path(__file__).resolve().parent.parent
SNAP = ROOT / "data" / "snapshots"

REGIONS = {
    "usa": dict(lists=lambda s: s.get("trinn2"), bench=["SPY"], eur=False, label="SPY", valuta="USD",
                out="forward.json", tekst="amerikanske selskaper"),
    "europa": dict(lists=lambda s: (s.get("europa") or {}).get("trinn2"),
                   bench=["EXSA.DE", "XSX6.DE", "MEUD.PA"], eur=True, label="STOXX 600", valuta="EUR",
                   out="forward_europa.json", tekst="europeiske selskaper"),
}


def load_snapshots():
    snaps = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(SNAP.glob("*.json"))]
    return sorted(snaps, key=lambda s: s["dato"])


def currency_map():
    data = json.loads((ROOT / "docs" / "data.json").read_text(encoding="utf-8"))
    return {r["ticker"]: r.get("currency") for r in data["rader"] if r.get("currency")}


def run_region(name, all_snaps, cur_map):
    cfg = REGIONS[name]
    out = ROOT / "docs" / cfg["out"]
    snaps = [dict(s, liste=cfg["lists"](s)) for s in all_snaps if cfg["lists"](s) is not None]
    base = {"oppdatert": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "antall_lister": len(snaps), "status": "venter", "referanse": cfg["label"], "valuta": cfg["valuta"],
            "metode": f"Hver søndag lagres listen over {cfg['tekst']} som består trinn 2. Strategien kjøper like store "
                      "andeler ved første handelsdag etter at listen ble publisert og bytter til ny liste neste uke. "
                      "Avkastning inkluderer utbytte"
                      + (" og er regnet om til euro, så valutabevegelser er med" if cfg["eur"] else "")
                      + ". Ingen transaksjonskostnader eller skatt."}
    if not snaps:
        out.write_text(json.dumps(base, ensure_ascii=False, indent=1), encoding="utf-8")
        return
    base["fra"] = snaps[0]["dato"]
    tickers = sorted({t for s in snaps for t in s["liste"]})
    start = (pd.Timestamp(snaps[0]["dato"]) - pd.Timedelta(days=7)).strftime("%Y-%m-%d")
    _, adj = download_prices(tickers + cfg["bench"], start=start)
    if cfg["eur"]:
        cur = {t: cur_map.get(t) for t in tickers}
        fxs = [fx_ticker(c) for c in major_currencies(cur.values())]
        fx = download_prices(fxs, start=start)[1] if fxs else pd.DataFrame()
        adj = to_eur(adj, cur, fx)
    first = trading_day(adj.index, snaps[0]["dato"], after=True)
    bench = pick_benchmark(adj, cfg["bench"], adj.index[-1])
    if bench is None or first is None:
        raise RuntimeError("Referanse eller kurser mangler")
    base["referanse_ticker"] = bench
    last = adj.index[-1]
    starts = [trading_day(adj.index, s["dato"], after=True) for s in snaps]
    periods = []
    for i, s in enumerate(snaps):
        if starts[i] is None or starts[i] >= last:
            break
        end = starts[i + 1] if i + 1 < len(snaps) and starts[i + 1] is not None and starts[i + 1] < last else last
        periods.append({"start": starts[i], "end": end, "tickers": s["liste"], "dato": s["dato"]})
    if not periods:
        out.write_text(json.dumps(base, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"{name}: ingen perioder med kurser ennå")
        return
    strat, b, sp, bp = run_periods(adj, periods, bench=bench)
    base.update({
        "status": "ok", "til": last.strftime("%Y-%m-%d"),
        "serie": series_out(strat, b, every=1),
        "perioder": [{"liste": p["dato"], "fra": a["fra"].strftime("%Y-%m-%d"), "til": a["til"].strftime("%Y-%m-%d"),
                      "n": a["n"], "strategi": round(a["avk"], 4), "spy": round(c["avk"], 4)}
                     for p, a, c in zip(periods, sp, bp)],
        "statistikk": {"strategi": stats(strat), "spy": stats(b)},
        "siste_liste": snaps[-1]["liste"],
    })
    out.write_text(json.dumps(base, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{name}: {len(periods)} perioder, til {base['til']}, referanse {bench}")


def main(argv=None):
    names = (argv or sys.argv[1:]) or list(REGIONS)
    snaps, cur_map, failed = load_snapshots(), currency_map(), 0
    for n in names:
        try:
            run_region(n, snaps, cur_map)
        except Exception as e:
            failed += 1
            print(f"{n}: FEIL {str(e)[:120]}", file=sys.stderr)
    return 1 if failed == len(names) else 0


if __name__ == "__main__":
    sys.exit(main())
