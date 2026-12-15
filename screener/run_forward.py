"""Fremovertest: hver ukes liste over beståtte selskaper følges fremover mot SPY."""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from .backtest import run_periods, series_out, stats, trading_day
from .prices import download_prices

ROOT = Path(__file__).resolve().parent.parent
SNAP = ROOT / "data" / "snapshots"
OUT = ROOT / "docs" / "forward.json"


def load_snapshots():
    snaps = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(SNAP.glob("*.json"))]
    return sorted(snaps, key=lambda s: s["dato"])


def main():
    snaps = load_snapshots()
    base = {"oppdatert": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "antall_lister": len(snaps), "status": "venter",
            "metode": "Hver søndag lagres listen over amerikanske selskaper som består trinn 2. Strategien kjøper like store andeler "
                      "ved første handelsdag etter at listen ble publisert og bytter til ny liste neste uke. "
                      "Avkastning inkluderer utbytte. Ingen transaksjonskostnader eller skatt."}
    if not snaps:
        OUT.write_text(json.dumps(base, ensure_ascii=False, indent=1), encoding="utf-8")
        return 0
    base["fra"] = snaps[0]["dato"]
    tickers = sorted({t for s in snaps for t in s["trinn2"]} | {"SPY"})
    _, adj = download_prices(tickers, start=(pd.Timestamp(snaps[0]["dato"]) - pd.Timedelta(days=7)).strftime("%Y-%m-%d"))
    if "SPY" not in adj.columns:
        raise RuntimeError("SPY mangler")
    last = adj.index[-1]
    starts = [trading_day(adj.index, s["dato"], after=True) for s in snaps]
    periods = []
    for i, s in enumerate(snaps):
        if starts[i] is None or starts[i] >= last:
            break
        end = starts[i + 1] if i + 1 < len(snaps) and starts[i + 1] is not None and starts[i + 1] < last else last
        periods.append({"start": starts[i], "end": end, "tickers": s["trinn2"], "dato": s["dato"]})
    if not periods:
        OUT.write_text(json.dumps(base, ensure_ascii=False, indent=1), encoding="utf-8")
        print("Ingen perioder med kurser ennå")
        return 0
    strat, bench, sp, bp = run_periods(adj, periods)
    base.update({
        "status": "ok", "til": last.strftime("%Y-%m-%d"),
        "serie": series_out(strat, bench, every=1),
        "perioder": [{"liste": p["dato"], "fra": a["fra"].strftime("%Y-%m-%d"), "til": a["til"].strftime("%Y-%m-%d"),
                      "n": a["n"], "strategi": round(a["avk"], 4), "spy": round(b["avk"], 4)}
                     for p, a, b in zip(periods, sp, bp)],
        "statistikk": {"strategi": stats(strat), "spy": stats(bench)},
        "siste_liste": snaps[-1]["trinn2"],
    })
    OUT.write_text(json.dumps(base, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Fremovertest: {len(periods)} perioder, til {base['til']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
