"""Henter kurser fra Yahoo Finance i bolker."""
import time

import pandas as pd
import yfinance as yf

from .run import with_retry


def download_prices(tickers, start, end=None, chunk=80, sleep=2.0):
    """Returnerer (close, adj): kurs justert for splitt, og kurs justert for splitt og utbytte."""
    closes, adjs = [], []
    tickers = list(dict.fromkeys(tickers))
    for i in range(0, len(tickers), chunk):
        part = tickers[i:i + chunk]
        df = with_retry(lambda: yf.download(part, start=start, end=end, auto_adjust=False,
                                            progress=False, threads=True, group_by="column"), 3)
        if df is None or df.empty:
            continue
        if not isinstance(df.columns, pd.MultiIndex):  # én ticker
            df.columns = pd.MultiIndex.from_product([df.columns, part[:1]])
        closes.append(df["Close"])
        adjs.append(df["Adj Close"])
        time.sleep(sleep)
    if not closes:
        raise RuntimeError("Ingen kurser hentet")
    close = pd.concat(closes, axis=1)
    adj = pd.concat(adjs, axis=1)
    for d in (close, adj):
        d.index = pd.to_datetime(d.index).tz_localize(None) if d.index.tz is not None else pd.to_datetime(d.index)
        d.sort_index(inplace=True)
    return close.loc[:, ~close.columns.duplicated()], adj.loc[:, ~adj.columns.duplicated()]
