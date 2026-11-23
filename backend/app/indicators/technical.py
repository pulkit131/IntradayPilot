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


def latest_order_flow(frame: pd.DataFrame) -> dict[str, float | str]:
    """Estimate visible volume pressure; this is a proxy, not exchange depth or true aggressor-flow data."""
    if frame.empty or len(frame) < 5:
        return {
            "label": "Unavailable",
            "pressure": "Unavailable",
            "volume_imbalance": 0.0,
            "relative_volume": 0.0,
            "vwap_deviation_pct": 0.0,
            "close_location": 0.5,
            "is_proxy": True,
        }

    recent = frame.iloc[-5:].copy()
    bullish_volume = recent.loc[recent["Close"] >= recent["Open"], "Volume"].sum()
    bearish_volume = recent.loc[recent["Close"] < recent["Open"], "Volume"].sum()
    total_volume = bullish_volume + bearish_volume
    imbalance = (bullish_volume - bearish_volume) / total_volume if total_volume > 0 else 0.0

    latest = frame.iloc[-1]
    high = float(latest["High"])
    low = float(latest["Low"])
    close = float(latest["Close"])
    open_price = float(latest["Open"])
    range_size = high - low
    close_location = (close - low) / range_size if range_size > 0 else 0.5

    vwap = latest.get("VWAP")
    rvol = latest.get("RVOL")
    vwap_deviation = ((close - float(vwap)) / close * 100) if vwap == vwap and close else 0.0
    relative_volume = float(rvol) if rvol == rvol else 0.0

    if imbalance > 0.15 and close_location >= 0.60 and close > open_price:
        pressure = "Buying pressure"
    elif imbalance < -0.15 and close_location <= 0.40 and close < open_price:
        pressure = "Selling pressure"
    else:
        pressure = "Neutral / mixed"

    label = "Strong" if pressure != "Neutral / mixed" and relative_volume >= 1.25 else (
        "Moderate" if pressure != "Neutral / mixed" and relative_volume >= 1.0 else "Weak"
    )

    return {
        "label": label,
        "pressure": pressure,
        "volume_imbalance": round(float(imbalance), 3),
        "relative_volume": round(relative_volume, 2),
        "vwap_deviation_pct": round(float(vwap_deviation), 3),
        "close_location": round(float(close_location), 3),
        "is_proxy": True,
    }


def latest_indicators(frame: pd.DataFrame) -> dict[str, float | None]:
    row = frame.iloc[-1]
    names = ("EMA20", "EMA50", "EMA100", "EMA200", "RSI", "MACD", "MACD_SIGNAL",
             "ATR", "VWAP", "BB_UPPER", "BB_LOWER", "RVOL")
    values: dict[str, float | None] = {}
    for name in names:
        value = row.get(name)
        values[name.lower()] = None if pd.isna(value) else float(value)
    return values
