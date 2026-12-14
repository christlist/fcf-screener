"""Henter data fra Yahoo Finance, beregner nøkkeltall og skriver docs/data.json og CSV."""
import argparse
import json
import math
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import yfinance as yf

from .config import CFG
from .metrics import classify, compute_metrics

ROOT = Path(__file__).resolve().parent.parent
_fx_cache = {}


def load_universe(path, sector=None, max_n=None, cfg=CFG):
    path = Path(path)
    df = pd.read_excel(path) if path.suffix.lower() in (".xlsx", ".xls") else pd.read_csv(path)
    df.columns = df.columns.str.strip()
    for c in ("Ticker", "Selskapsnavn", "Sektor"):
        if c not in df.columns:
            raise ValueError(f"Kolonnen '{c}' mangler i {path}")
    if "Industri" not in df.columns:
        df["Industri"] = ""
    df = df.drop_duplicates("Ticker")
    txt = (df["Sektor"].astype(str) + " " + df["Industri"].astype(str)).str.lower()
    excl = txt.apply(lambda t: any(k in t for k in cfg["EXCLUDE_KEYWORDS"]))
    n_excl = int(excl.sum())
    df = df[~excl]
    if sector:
        wanted = [sector] if isinstance(sector, str) else list(sector)
        df = df[df["Sektor"].isin(wanted) | df["Industri"].isin(wanted)]
    if max_n:
        df = df.head(max_n)
    return df.reset_index(drop=True), n_excl


def with_retry(fn, retries):
    for i in range(retries):
        try:
            return fn()
        except Exception:
            if i == retries - 1:
                raise
            time.sleep(2 ** (i + 1))


def fx_rate(fin_cur, mkt_cur, retries):
    """Kurs for å konvertere regnskapsvaluta til handelsvaluta. None hvis ukjent."""
    if not fin_cur or not mkt_cur or fin_cur == mkt_cur:
        return 1.0
    key = (fin_cur, mkt_cur)
    if key not in _fx_cache:
        def get():
            h = yf.Ticker(f"{fin_cur}{mkt_cur}=X").history(period="5d")["Close"].dropna()
            return float(h.iloc[-1]) if len(h) else None
        try:
            _fx_cache[key] = with_retry(get, retries)
        except Exception:
            _fx_cache[key] = None
    return _fx_cache[key]


def fetch_ticker(ticker, meta, cfg=CFG):
    r = {"ticker": ticker, "name": meta.get("Selskapsnavn"), "sector": meta.get("Sektor"),
         "industry": meta.get("Industri"), "status": "OK"}
    try:
        t = yf.Ticker(ticker)
        info = with_retry(lambda: t.get_info(), cfg["RETRIES"]) or {}
        if not info.get("marketCap"):
            r["status"] = "Mangler markedsverdi"
            return r
        fx = fx_rate(info.get("financialCurrency"), info.get("currency"), cfg["RETRIES"])
        if fx is None:
            r["status"] = "Mangler valutakurs"
            return r
        tabs = with_retry(lambda: dict(
            cf_a=t.cashflow, cf_q=t.quarterly_cashflow,
            inc_a=t.income_stmt, inc_q=t.quarterly_income_stmt,
            bs_a=t.balance_sheet, bs_q=t.quarterly_balance_sheet), cfg["RETRIES"])
        r.update(compute_metrics(info, fx=fx, cfg=cfg, **tabs))
        r["fx"] = fx
        r["currency"] = info.get("currency")
    except Exception as e:
        r["status"] = f"Feil: {str(e)[:80]}"
    return r


def clean(v):
    if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
        return None
    if hasattr(v, "item"):
        return clean(v.item())
    return v


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--universe", default=str(ROOT / "data" / "universe.csv"))
    ap.add_argument("--sector", default=None, help="Sektor eller industri (eksakt navn)")
    ap.add_argument("--max", type=int, default=None)
    ap.add_argument("--out", default=str(ROOT / "docs"))
    a = ap.parse_args(argv)

    uni, n_excl = load_universe(a.universe, a.sector, a.max)
    meta = uni.set_index("Ticker").to_dict("index")
    print(f"Univers: {len(uni)} selskaper ({n_excl} finans og eiendom utelatt)", flush=True)

    rows = []
    for i, tk in enumerate(uni["Ticker"], 1):
        rows.append(classify(fetch_ticker(tk, meta[tk])))
        if i % 25 == 0 or i == len(uni):
            print(f"[{i}/{len(uni)}]", flush=True)
        time.sleep(CFG["SLEEP_SECONDS"])

    df = pd.DataFrame(rows)
    ok = int((df["status"] == "OK").sum())
    ratio = ok / max(len(df), 1)
    if ratio < CFG["MIN_SUCCESS_RATIO"]:
        print(f"Kun {ok} av {len(df)} hentet. Avbryter og beholder forrige data.", file=sys.stderr)
        return 1

    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    recs = [{k: clean(v) for k, v in rec.items()} for rec in df.to_dict("records")]
    payload = {
        "oppdatert": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "univers": len(uni), "hentet": ok, "utelatt_finans": n_excl,
        "config": {k: v for k, v in CFG.items() if k.isupper() and k not in ("EXCLUDE_KEYWORDS",)},
        "rader": recs,
    }
    (out / "data.json").write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    df.to_csv(out / "screener.csv", index=False, sep=";", decimal=",")
    okdf = df[df["status"] == "OK"]
    snap = {"dato": payload["oppdatert"][:10], "univers": len(uni), "hentet": ok,
            "trinn1": sorted(okdf[okdf["pass_trinn1"] == True]["ticker"]),
            "trinn2": sorted(okdf[okdf["pass_trinn2"] == True]["ticker"])}
    snapdir = ROOT / "data" / "snapshots"
    snapdir.mkdir(parents=True, exist_ok=True)
    (snapdir / f"{snap['dato']}.json").write_text(json.dumps(snap, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Ferdig: {ok} hentet, {int(df['pass_trinn1'].fillna(False).sum())} bestod trinn 1, "
          f"{int(df['pass_trinn2'].fillna(False).sum())} bestod trinn 2.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
