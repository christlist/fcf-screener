"""Terskler og valg. Terskelverdiene er tommelfingerregler, ikke utledet fra data."""

CFG = {
    # Trinn 1: kvalitet
    "FCF_YIELD_MIN_PCT": 4.0,     # FCF / markedsverdi
    "FCF_NI_RATIO_MIN": 1.0,      # FCF / resultat (krever resultat > 0)
    "ROIC_MIN_PCT": 15.0,         # NOPAT / gjennomsnittlig investert kapital
    "NET_DEBT_EBITDA_MAX": 2.0,   # netto gjeld / EBITDA
    # Trinn 2: vekst
    "FCF_CAGR_3Y_MIN_PCT": 8.0,   # FCF CAGR over 3 år
    "CAGR_REQUIRE_ROBUST": True,  # krev også at log lineær trend over 4 år >= terskel

    # Metodevalg
    "USE_SBC_ADJUSTED": True,     # filtrer på FCF minus aksjebasert kompensasjon
    "ROIC_NEG_IC_PASS": True,     # negativ investert kapital med positiv NOPAT regnes som bestått (n/m)
    "NET_DEBT_EXCLUDE_LEASES": True,  # leasing holdes utenfor gjeld (US GAAP, EBITDA er etter leasingkostnad)
    "DEFAULT_TAX_RATE": 0.21,
    "TAX_RATE_MIN": 0.05,
    "TAX_RATE_MAX": 0.40,

    # Univers
    # Finans og eiendom utelates: FCF, ROIC og netto gjeld/EBITDA er ikke meningsfulle der.
    "EXCLUDE_KEYWORDS": ["financ", "bank", "insurance", "reit", "real estate",
                         "capital markets", "asset management", "mortgage", "property", "assurance", "brokerage"],

    # Henting
    "SLEEP_SECONDS": 0.6,
    "RETRIES": 3,
    "MIN_SUCCESS_RATIO": 0.5,     # under dette avbrytes kjøringen og gamle data beholdes
}
