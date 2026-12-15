"""Tester av universbygging og valutaenheter. Små konstruerte tabeller, ingen nettverkskall."""
import pandas as pd

from screener.run import cap_is_minor, fx_rate, load_universe
from screener.universe import combine, norm_sector, parse_table, to_rows, yahoo_ticker


def test_yahoo_ticker_rules():
    assert yahoo_ticker("OSE: AKRBP", ".OL") == "AKRBP.OL"
    assert yahoo_ticker("Euronext Brussels: ABI", ".BR") == "ABI.BR"
    assert yahoo_ticker("MAERSK A", ".CO") == "MAERSK-A.CO"
    assert yahoo_ticker("BT.A", ".L") == "BT-A.L"
    assert yahoo_ticker("BP.", ".L") == "BP.L"
    assert yahoo_ticker("ADDT-B.ST", ".ST") == "ADDT-B.ST"
    assert yahoo_ticker("AIR.PA", ".DE") == "AIR.PA"     # ticker med eget suffiks beholdes
    assert yahoo_ticker(float("nan"), ".OL") is None


def test_parse_table_picks_right_table_and_formats():
    junk = pd.DataFrame({"A": [1, 2]})
    good = pd.DataFrame({"Company": ["Aker BP", "Equinor"] * 5, "Ticker symbol": ["OSE: AKRBP", "OSE: EQNR"] * 5,
                         "ICB subsector": ["oil: crude producers"] * 10})
    spec = dict(name="OBX", tick="ticker", suffix=".OL", min=8)
    out = parse_table([junk, good], spec)
    assert out is not None and out["Ticker"].iloc[0] == "AKRBP.OL"
    assert parse_table([junk], spec) is None
    assert parse_table([good.head(3)], spec) is None   # for få rader betyr at siden har endret seg


def test_norm_sector_and_to_rows():
    assert norm_sector("Automotive") == "Consumer Discretionary"
    assert norm_sector("Investment Banking and Brokerage Services") == "Financials"
    assert norm_sector("oil: crude producers") == "Energy"
    assert norm_sector("ukjent greie") == "Annet"
    df = pd.DataFrame({"Ticker": ["EQNR.OL", "SAP.DE"], "Selskapsnavn": ["Equinor", "SAP"], "Industri": ["oil", "software"]})
    r = to_rows(df, dict(name="X"))
    assert list(r["Region"]) == ["Norden", "Europa"] and list(r["Land"]) == ["Norge", "Tyskland"]
    assert (r["Regnskap"] == "IFRS").all()


def test_combine_merges_index_names():
    a = pd.DataFrame({"Ticker": ["AIR.PA"], "Selskapsnavn": ["Airbus"], "Indeks": ["DAX"]})
    b = pd.DataFrame({"Ticker": ["AIR.PA", "OR.PA"], "Selskapsnavn": ["Airbus", "L'Oréal"], "Indeks": ["CAC 40", "CAC 40"]})
    c = combine([a, b])
    assert len(c) == 2 and c.set_index("Ticker").loc["AIR.PA", "Indeks"] == "DAX, CAC 40"


def test_fx_minor_units_without_network():
    assert fx_rate("GBP", "GBp", 1, cap_in_minor=True) == 100.0
    assert fx_rate("GBP", "GBp", 1, cap_in_minor=False) == 1.0
    assert fx_rate("EUR", "EUR", 1) == 1.0
    assert fx_rate(None, "EUR", 1) == 1.0


def test_cap_is_minor_detects_unit():
    base = {"currency": "GBp", "currentPrice": 2000.0, "sharesOutstanding": 1e6}
    assert cap_is_minor(dict(base, marketCap=2000.0 * 1e6)) is True     # kurs ganger antall, i pence
    assert cap_is_minor(dict(base, marketCap=20.0 * 1e6)) is False      # i pund
    assert cap_is_minor(dict(base, marketCap=5e6)) is None              # uklart
    assert cap_is_minor({"currency": "GBp"}) is None
    assert cap_is_minor({"currency": "USD"}) is True


def test_load_universe_defaults_and_region(tmp_path):
    f = tmp_path / "u.csv"
    pd.DataFrame({"Ticker": ["A", "B.OL"], "Selskapsnavn": ["a", "b"], "Sektor": ["Industrials", "Energy"],
                  "Region": ["USA", "Norden"]}).to_csv(f, index=False)
    uni, _ = load_universe(f)
    assert len(uni) == 2 and "Regnskap" in uni.columns
    uni, _ = load_universe(f, region="Norden")
    assert list(uni["Ticker"]) == ["B.OL"]
