import pandas as pd


def add_indicators(frame: pd.DataFrame) -> pd.DataFrame:
    """Compute indicators using only current and prior bars (no future data)."""
    result = frame.copy()
    close = result["Close"]
    high = result["High"]
    low = result["Low"]
    volume = result["Volume"]
    for period in (20, 50, 100, 200):
        result[f"EMA{period}"] = close.ewm(span=period, adjust=False, min_periods=period).mean()

    delta = close.diff()
    average_gain = delta.clip(lower=0).ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    average_loss = (-delta.clip(upper=0)).ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    relative_strength = average_gain / average_loss.replace(0, float("nan"))
    result["RSI"] = 100 - (100 / (1 + relative_strength))
    result.loc[(average_loss == 0) & (average_gain > 0), "RSI"] = 100

    fast = close.ewm(span=12, adjust=False, min_periods=12).mean()
    slow = close.ewm(span=26, adjust=False, min_periods=26).mean()
    result["MACD"] = fast - slow
    result["MACD_SIGNAL"] = result["MACD"].ewm(span=9, adjust=False, min_periods=9).mean()

    prior_close = close.shift(1)
    true_range = pd.concat(
        [(high - low), (high - prior_close).abs(), (low - prior_close).abs()], axis=1
    ).max(axis=1)
    result["ATR"] = true_range.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()

    typical = (high + low + close) / 3
    session = result.index.date
    cumulative_value = (typical * volume).groupby(session).cumsum()
    cumulative_volume = volume.groupby(session).cumsum().replace(0, float("nan"))
    result["VWAP"] = cumulative_value / cumulative_volume

    middle = close.rolling(20, min_periods=20).mean()
    deviation = close.rolling(20, min_periods=20).std()
    result["BB_UPPER"] = middle + 2 * deviation
    result["BB_LOWER"] = middle - 2 * deviation
    result["RVOL"] = volume / volume.rolling(20, min_periods=20).mean().replace(0, float("nan"))
    return result


def latest_indicators(frame: pd.DataFrame) -> dict[str, float | None]:
    row = frame.iloc[-1]
    names = ("EMA20", "EMA50", "EMA100", "EMA200", "RSI", "MACD", "MACD_SIGNAL",
             "ATR", "VWAP", "BB_UPPER", "BB_LOWER", "RVOL")
    values: dict[str, float | None] = {}
    for name in names:
        value = row.get(name)
        values[name.lower()] = None if pd.isna(value) else float(value)
    return values
