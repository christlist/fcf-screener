"""Bygger tickerlisten. USA fra data/universe_usa.csv, Europa fra indeksoversikter på Wikipedia.
Hvis en indeks ikke kan leses, beholdes forrige versjon av den fra eksisterende fil."""
import io
import re
import sys
from pathlib import Path

import pandas as pd
import requests

ROOT = Path(__file__).resolve().parent.parent
USA = ROOT / "data" / "universe_usa.csv"
OUT = ROOT / "data" / "universe.csv"
UA = {"User-Agent": "fcf-screener-universe-builder"}

# page: Wikipedia-side. key: del av kolonnenavnet til tickerkolonnen. suffix: Yahoo-suffiks.
INDICES = [
    dict(name="OBX", page="OBX_Index", tick="ticker", suffix=".OL", min=20),
    dict(name="OMXS30", page="OMX_Stockholm_30", tick="ticker", suffix=".ST", min=25),
    dict(name="OMXC25", page="OMX_Copenhagen_25", tick="ticker", suffix=".CO", min=20),
    dict(name="OMXH25", page="OMX_Helsinki_25", tick="ticker", suffix=".HE", min=20),
    dict(name="DAX", page="DAX", tick="ticker", suffix=".DE", min=35),
    dict(name="MDAX", page="MDAX", tick="symbol", suffix=".DE", min=45),
    dict(name="CAC 40", page="CAC_40", tick="ticker", suffix=".PA", min=35),
    dict(name="AEX", page="AEX_index", tick="ticker", suffix=".AS", min=20),
    dict(name="BEL 20", page="BEL_20", tick="ticker", suffix=".BR", min=18),
    dict(name="IBEX 35", page="IBEX_35", tick="ticker", suffix=".MC", min=30),
    dict(name="FTSE MIB", page="FTSE_MIB", tick="ticker", suffix=".MI", min=35),
    dict(name="SMI", page="Swiss_Market_Index", tick="ticker", suffix=".SW", min=18),
    dict(name="FTSE 100", page="FTSE_100_Index", tick="ticker", suffix=".L", min=90),
    dict(name="FTSE 250", page="FTSE_250_Index", tick="ticker", suffix=".L", min=200),
    dict(name="PSI", page="PSI-20", tick="ticker", suffix=".LS", min=14),
]
LAND = {".OL": "Norge", ".ST": "Sverige", ".CO": "Danmark", ".HE": "Finland", ".DE": "Tyskland",
        ".PA": "Frankrike", ".AS": "Nederland", ".BR": "Belgia", ".MC": "Spania", ".MI": "Italia",
        ".SW": "Sveits", ".L": "Storbritannia", ".LS": "Portugal"}
NORDEN = {"Norge", "Sverige", "Danmark", "Finland"}
SUFFIXES = tuple(sorted(LAND, key=len, reverse=True))

# Enkel oversettelse til omtrent GICS sektorer. Rekkefølgen avgjør.
SECTORS = [
    ("Financials", ["financ", "bank", "insur", "assur", "brokerage", "asset manag", "capital market", "mortgage"]),
    ("Real Estate", ["real estate", "property", "reit"]),
    ("Utilities", ["utilit", "electric", "water", "renewable"]),
    ("Energy", ["oil", "drilling", "gas", "energy", "coal", "petrol"]),
    ("Information Technology", ["software", "semiconductor", "technology hardware", "it services", "computer", "electronic", "information tech", "technology"]),
    ("Health Care", ["health", "pharma", "biotech", "medical", "life science"]),
    ("Communication Services", ["telecom", "communication", "media", "entertainment", "interactive"]),
    ("Consumer Staples", ["farming", "fishing", "agricultur", "food", "beverage", "staples", "tobacco", "household", "personal care", "grocery", "personal goods"]),
    ("Consumer Discretionary", ["retail", "automobile", "auto ", "apparel", "leisure", "travel", "hotel", "consumer", "luxury", "cars", "textile", "restaurant", "gambling", "home", "airline", "automotive", "e-commerce", "clothing", "delivery", "meal", "sport"]),
    ("Materials", ["chemi", "fertili", "aluminum", "aluminium", "packaging", "basic", "metal", "mining", "steel", "paper", "forest", "material", "construction material", "cement"]),
    ("Industrials", ["industrial", "aerospace", "defen", "machinery", "construction", "transport", "shipping", "marine", "logistic", "engineering", "building", "capital goods", "support services", "commercial", "business", "distribution", "airport", "waste", "service", "trading", "rental"]),
]


def norm_sector(text):
    t = f" {str(text).lower()} "
    for name, kws in SECTORS:
        if any(k in t for k in kws):
            return name
    return "Annet"


def find_col(df, key):
    for c in df.columns:
        if key.lower() in str(c).lower():
            return c
    return None


def yahoo_ticker(raw, suffix):
    t = str(raw).strip()
    if t.lower() in ("nan", ""):
        return None
    t = t.split(":")[-1].strip()                 # "OSE: AKRBP" og "Euronext Brussels: ABI"
    t = re.sub(r"\[.*?\]", "", t).strip()        # fotnoter
    t = t.rstrip(".")                            # "BP." i FTSE
    if any(t.upper().endswith(s.upper()) for s in SUFFIXES):
        return t.upper() if "." in t else t
    t = t.replace(" ", "-").replace(".", "-").upper()
    return t + suffix


# Kjente avvik mellom Wikipedia og Yahoo
TICKER_FIX = {"ROP.SW": "ROG.SW"}


def parse_table(tables, spec):
    """Velger riktig tabell og returnerer DataFrame med Ticker, Selskapsnavn, Sektor."""
    for t in tables:
        tc = find_col(t, spec["tick"])
        if tc is None or len(t) < spec["min"] // 2:
            continue
        nc = find_col(t, "company") or find_col(t, "name")
        sc = find_col(t, "sector") or find_col(t, "industry")
        if nc is None:
            continue
        out = pd.DataFrame({
            "Ticker": [yahoo_ticker(x, spec["suffix"]) for x in t[tc]],
            "Selskapsnavn": t[nc].astype(str).str.replace(r"\[.*?\]", "", regex=True).str.strip(),
            "Industri": t[sc].astype(str).replace("nan", "") if sc is not None else "",
        })
        out["Ticker"] = out["Ticker"].replace(TICKER_FIX)
        out = out.dropna(subset=["Ticker"])
        out = out[out["Ticker"].str.len() > 2]
        if len(out) >= spec["min"]:
            return out
    return None


def to_rows(df, spec):
    df = df.copy()
    df["Sektor"] = df["Industri"].apply(norm_sector)
    df["Indeks"] = spec["name"]
    df["Regnskap"] = "IFRS"

    def land(t):
        for s in SUFFIXES:
            if t.endswith(s):
                return LAND[s]
        return "Ukjent"
    df["Land"] = df["Ticker"].apply(land)
    df["Region"] = df["Land"].apply(lambda x: "Norden" if x in NORDEN else "Europa")
    return df[["Ticker", "Selskapsnavn", "Sektor", "Industri", "Region", "Land", "Indeks", "Regnskap"]]


def fetch_tables(page):
    r = requests.get(f"https://en.wikipedia.org/wiki/{page}", headers=UA, timeout=30)
    r.raise_for_status()
    return pd.read_html(io.StringIO(r.text))


def combine(frames):
    """Slår sammen og fjerner dubletter. Indeksnavn slås sammen for tickere i flere indekser."""
    df = pd.concat(frames, ignore_index=True)
    idx = df.groupby("Ticker")["Indeks"].apply(lambda s: ", ".join(dict.fromkeys(s)))
    df = df.drop_duplicates("Ticker").drop(columns="Indeks")
    df["Indeks"] = df["Ticker"].map(idx)
    return df.reset_index(drop=True)


def main():
    usa = pd.read_csv(USA)
    old = pd.read_csv(OUT) if OUT.exists() else None
    frames, status = [usa], {}
    for spec in INDICES:
        try:
            df = parse_table(fetch_tables(spec["page"]), spec)
            if df is None:
                raise ValueError("fant ikke tabell med nok rader")
            frames.append(to_rows(df, spec))
            status[spec["name"]] = f"{len(df)} fra Wikipedia"
        except Exception as e:
            kept = old[old["Indeks"].fillna("").str.contains(spec["name"], regex=False)] if old is not None else None
            if kept is not None and len(kept):
                frames.append(kept)
                status[spec["name"]] = f"FEIL ({str(e)[:50]}), beholdt {len(kept)} fra forrige fil"
            else:
                status[spec["name"]] = f"FEIL ({str(e)[:50]}), ingen reserve"
    for k, v in status.items():
        print(f"{k:10} {v}")
    out = combine(frames)
    out.to_csv(OUT, index=False)
    print(f"Totalt {len(out)} tickere. Per region: {out['Region'].value_counts().to_dict()}")
    return 0 if all("FEIL" not in v for v in status.values()) else 2


if __name__ == "__main__":
    sys.exit(main())
