from datetime import datetime, timedelta, timezone
from threading import Lock
from time import monotonic

import pandas as pd
import yfinance as yf


SOURCE = "Yahoo Finance (yfinance; supplementary, may be delayed)"
CACHE_TTL_SECONDS = 45
_history_cache: dict[tuple[str, str, str], tuple[float, pd.DataFrame]] = {}
_cache_lock = Lock()

UNIVERSE = [
    ("RELIANCE.NS", "Reliance Industries"),
    ("HDFCBANK.NS", "HDFC Bank"),
    ("ICICIBANK.NS", "ICICI Bank"),
    ("SBIN.NS", "State Bank of India"),
    ("INFY.NS", "Infosys"),
    ("TCS.NS", "Tata Consultancy Services"),
    ("BHARTIARTL.NS", "Bharti Airtel"),
    ("LT.NS", "Larsen & Toubro"),
    ("AXISBANK.NS", "Axis Bank"),
    ("KOTAKBANK.NS", "Kotak Mahindra Bank"),
    ("ITC.NS", "ITC"),
    ("MARUTI.NS", "Maruti Suzuki"),
    ("SUNPHARMA.NS", "Sun Pharmaceutical"),
    ("TATASTEEL.NS", "Tata Steel"),
    ("BAJFINANCE.NS", "Bajaj Finance"),
    ("ETERNAL.NS", "Eternal"),
    ("JIOFIN.NS", "Jio Financial Services"),
    ("NYKAA.NS", "FSN E-Commerce Ventures"),
    ("POLICYBZR.NS", "PB Fintech"),
]

INDEX_SYMBOLS = [
    ("NIFTY 50", "^NSEI"),
    ("BANK NIFTY", "^NSEBANK"),
    ("INDIA VIX", "^INDIAVIX"),
]


def fetch_history(symbol: str, period: str = "5d", interval: str = "5m") -> pd.DataFrame:
    """Fetch bars from the explicitly identified supplementary provider."""
    key = (symbol, period, interval)
    with _cache_lock:
        cached = _history_cache.get(key)
        if cached and monotonic() - cached[0] <= CACHE_TTL_SECONDS:
            return cached[1].copy()
        ticker = yf.Ticker(symbol)
        frame = ticker.history(period=period, interval=interval, auto_adjust=False)
        if frame.empty:
            return frame
        frame.columns = [str(column).title() for column in frame.columns]
        frame.index = pd.to_datetime(frame.index)
        if frame.index.tz is None:
            frame.index = frame.index.tz_localize("UTC")
        else:
            frame.index = frame.index.tz_convert("UTC")
        frame = frame.dropna(subset=["Open", "High", "Low", "Close", "Volume"])
        _history_cache[key] = (monotonic(), frame.copy())
        return frame


def fetch_index(symbol: str) -> tuple[float | None, float | None, datetime | None]:
    frame = fetch_history(symbol, period="5d", interval="5m")
    now = pd.Timestamp.now(tz="UTC")
    frame = frame.loc[frame.index + timedelta(minutes=5) <= now]
    if len(frame) < 2:
        return None, None, None
    price = float(frame["Close"].iloc[-1])
    sessions = frame.groupby(frame.index.date)
    session_dates = list(sessions.groups)
    previous = float(sessions.get_group(session_dates[-2])["Close"].iloc[-1]) if len(session_dates) >= 2 else float(frame["Close"].iloc[0])
    if len(session_dates) == 1:
        previous = float(sessions.get_group(session_dates[-1])["Open"].iloc[0])
    change = (price / previous - 1) * 100 if previous else None
    return price, change, frame.index[-1].to_pydatetime()


def fetch_backtest_history(symbol: str) -> pd.DataFrame:
    """Bound backtest input to Yahoo's available 60-day 15-minute range."""
    return fetch_history(symbol, period="60d", interval="15m")
