# FCF Quality Screener

Todelt screening av aksjer på kvalitet og vekst. Resultatet publiseres på GitHub Pages og oppdateres hver søndag av GitHub Actions.

## Filtre

Trinn 1 (alle må bestås): FCF yield ≥ 4 %, FCF/resultat ≥ 1, ROIC ≥ 15 %, netto gjeld/EBITDA < 2.
Trinn 2: FCF CAGR 3 år ≥ 8 % (og trend over fire år over samme terskel). CapEx/omsetning vises som informasjon.

Terskler og metodevalg ligger i `screener/config.py`. Metodebeskrivelsen står på siden.

## Kjøre lokalt

```bash
pip install -r requirements.txt
python -m pytest -q
python -m screener.run --max 20            # rask test
python -m screener.run                     # hele universet
python -m screener.run --sector "Information Technology"
```

Resultat skrives til `docs/data.json` og `docs/screener.csv`.

Backtest: `python -m screener.run_forward` (fremovertest) og `python -m screener.run_historical` (historisk, kjøres bare hvis filen mangler). USA sammenlignes med SPY og Europa med STOXX 600 (iShares-fondet EXSA.DE, med reserve XSX6.DE og MEUD.PA), og europeiske kurser regnes om til euro. Slett `docs/historisk*.json` for å kjøre den historiske testen på nytt.

## Eget univers

Legg en CSV eller Excel-fil med kolonnene `Ticker`, `Selskapsnavn`, `Sektor` (og gjerne `Industri`) i `data/` og bytt filen i workflowen med `--universe data/min_fil.xlsx`. Standard er S&P 500 og store europeiske indekser (`data/universe.csv`), bygget av `python -m screener.universe` (USA fra `data/universe_usa.csv`, Europa fra Wikipedia). Regioner: USA, Norden, Europa. Bruk `--region Norden` for et utvalg. Ticker skrives i Yahoo-format (for eksempel `BRK-B`, `EQNR.OL`).

## Begrensninger

Datakilden er Yahoo Finance via yfinance, uten garanti for nøyaktighet. Yahoo kan begrense forespørsler fra GitHub sine IP-adresser. Hvis færre enn halvparten av selskapene hentes, avbrytes kjøringen og forrige resultat beholdes.

Ikke investeringsråd.
