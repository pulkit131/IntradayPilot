from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pandas as pd

from app.config import get_settings
from app.indicators.technical import add_indicators, latest_indicators
from app.providers.yahoo import SOURCE
from app.schemas import DataStatus, Opportunity, Signal
from app.services.risk import calculate_position_size


MINIMUM_BARS = 210
MINIMUM_SAMPLES = 30
BAR_INTERVAL_MINUTES = 5
ENTRY_WINDOW_START = (9, 30)
ENTRY_WINDOW_END = (15, 15)


def entry_window_is_open(now: datetime | None = None) -> bool:
    india_now = (now or datetime.now(timezone.utc)).astimezone(ZoneInfo("Asia/Kolkata"))
    return india_now.weekday() < 5 and (
        (india_now.hour, india_now.minute) >= ENTRY_WINDOW_START
        and (india_now.hour, india_now.minute) < ENTRY_WINDOW_END
    )


def data_status(index: datetime | None, bars: int) -> DataStatus:
    if index is None:
        return DataStatus(
            source=SOURCE,
            observed_at=None,
            freshness_minutes=None,
            quality="unavailable",
            message="Data unavailable — signal disabled.",
        )
    observed = index if index.tzinfo else index.replace(tzinfo=timezone.utc)
    bar_close = observed.astimezone(timezone.utc) + timedelta(minutes=BAR_INTERVAL_MINUTES)
    age = max(0.0, (datetime.now(timezone.utc) - bar_close).total_seconds() / 60)
    limit = get_settings().market_data_max_age_minutes
    quality = "good" if age <= limit else "stale"
    if bars < MINIMUM_BARS:
        quality = "insufficient"
    message = "Fresh provider data." if quality == "good" else (
        f"Latest bar is {age:.0f} minutes old; signal disabled." if quality == "stale"
        else f"Only {bars} bars available; at least {MINIMUM_BARS} are required."
    )
    return DataStatus(
        source=SOURCE,
        observed_at=observed.astimezone(timezone.utc),
        freshness_minutes=round(age, 1),
        quality=quality,
        message=message,
    )


def _historical_probability(frame: pd.DataFrame, direction: str) -> tuple[float | None, int]:
    """Estimate target-before-stop frequency from prior occurrences of the same setup.

    Each historical setup is evaluated on subsequent bars only. A bar crossing both
    stop and target is counted as a stop (conservative with OHLC-only data).
    """
    enriched = add_indicators(frame)
    close = enriched["Close"]
    ema20, ema50 = enriched["EMA20"], enriched["EMA50"]
    rsi, vwap, rvol = enriched["RSI"], enriched["VWAP"], enriched["RVOL"]
    if direction == "BUY":
        setup = (close > ema20) & (ema20 > ema50) & (close > vwap) & (rsi.between(52, 72)) & (rvol >= 1)
    else:
        setup = (close < ema20) & (ema20 < ema50) & (close < vwap) & (rsi.between(28, 48)) & (rvol >= 1)
    atr = enriched["ATR"]
    records: list[int] = []
    # Sample the beginning of each setup cluster; outcomes use later bars only.
    starts = setup.fillna(False) & ~setup.shift(1, fill_value=False)
    for position in range(max(0, len(enriched) - 500), len(enriched) - 13):
        if not bool(starts.iloc[position]):
            continue
        entry = float(close.iloc[position])
        risk = float(atr.iloc[position]) if pd.notna(atr.iloc[position]) else 0
        if risk <= 0:
            continue
        stop = entry - risk if direction == "BUY" else entry + risk
        target = entry + 1.5 * risk if direction == "BUY" else entry - 1.5 * risk
        outcome = 0
        resolved = False
        for later in range(position + 1, min(position + 13, len(enriched))):
            if enriched.index[later].date() != enriched.index[position].date():
                break
            bar = enriched.iloc[later]
            if direction == "BUY":
                hit_stop, hit_target = float(bar["Low"]) <= stop, float(bar["High"]) >= target
            else:
                hit_stop, hit_target = float(bar["High"]) >= stop, float(bar["Low"]) <= target
            if hit_stop:
                outcome = 0
                resolved = True
                break
            if hit_target:
                outcome = 1
                resolved = True
                break
        if resolved:
            records.append(outcome)
    count = len(records)
    return (sum(records) / count if count >= MINIMUM_SAMPLES else None), count


def analyze(
    symbol: str,
    company: str,
    frame: pd.DataFrame,
    *,
    capital: float | None = None,
    risk_percent: float | None = None,
    daily_allocation_remaining: float | None = None,
    allow_low_sample_candidate: bool = False,
) -> Opportunity:
    if frame.empty:
        raise ValueError(f"No market data returned for {symbol}")
    now = datetime.now(timezone.utc)
    completed = frame.index + timedelta(minutes=BAR_INTERVAL_MINUTES) <= now
    frame = frame.loc[completed]
    if frame.empty:
        return Opportunity(
            symbol=symbol, company=company, price=None, change_percent=None, opportunity_score=None,
            indicators={}, timeframe_trend={},
            signal=Signal(direction="WAIT", enabled=False, reason="No completed five-minute bar is available."),
            data=data_status(None, 0),
        )
    enriched = add_indicators(frame)
    row = enriched.iloc[-1]
    price = float(row["Close"])
    sessions = list(enriched.groupby(enriched.index.date))
    if len(sessions) > 1:
        reference = float(sessions[-2][1]["Close"].iloc[-1])
    else:
        reference = float(enriched["Open"].iloc[0])
    previous = reference or price
    change = (price / previous - 1) * 100 if previous else 0
    data = data_status(enriched.index[-1].to_pydatetime(), len(enriched))
    indicators = latest_indicators(enriched)
    required = ("ema20", "ema50", "rsi", "atr", "vwap")
    if data.quality != "good" or not entry_window_is_open(now) or any(indicators[key] is None for key in required):
        reason = data.message if data.quality != "good" else "Indicators unavailable; signal disabled."
        if data.quality == "good" and not entry_window_is_open(now):
            reason = "Outside the 9:30 AM–3:15 PM IST paper-entry window; new entries are disabled."
        elif data.quality == "good" and any(indicators[key] is None for key in required):
            reason = "Indicators unavailable; signal disabled."
        signal = Signal(direction="WAIT", enabled=False, reason=reason)
        trends = {"5m": "Unavailable", "15m": "Unavailable", "30m": "Unavailable", "1h": "Unavailable", "1d": "Unavailable"}
        return Opportunity(symbol=symbol, company=company, price=price, change_percent=round(change, 2),
                           opportunity_score=None,
                           indicators=indicators, timeframe_trend=trends, signal=signal, data=data)

    ema20, ema50 = indicators["ema20"], indicators["ema50"]
    rsi, atr, vwap = indicators["rsi"], indicators["atr"], indicators["vwap"]
    assert ema20 is not None and ema50 is not None and rsi is not None and atr is not None and vwap is not None
    rvol = indicators["rvol"]
    score = 45
    aligned = price > ema20 > ema50 if price > vwap else price < ema20 < ema50
    score += 15 if aligned else -8
    score += 10 if ((price > vwap and price > ema20) or (price < vwap and price < ema20)) else -8
    score += 8 if 52 <= rsi <= 72 or 28 <= rsi <= 48 else -5
    score += max(-15, min(15, round((rvol - 1) * 10))) if rvol is not None else -10
    score -= min(20, round(max(0, atr / price - 0.01) * 1000)) if price > 0 else 20
    opportunity_score = max(0, min(100, score))
    trends = timeframe_trends(enriched)
    is_buy = price > ema20 > ema50 and price > vwap and 52 <= rsi <= 72 and trends["15m"] == "Bullish"
    is_sell = price < ema20 < ema50 and price < vwap and 28 <= rsi <= 48 and trends["15m"] == "Bearish"
    direction = "BUY" if is_buy else "SELL" if is_sell else "WAIT"
    if direction == "WAIT":
        reason = "No aligned multi-timeframe EMA/VWAP and momentum setup; wait for clearer confirmation."
    else:
        reason = (
            f"Price is {'above' if is_buy else 'below'} VWAP with aligned EMA20/EMA50 "
            f"and RSI at {rsi:.0f}; setup remains subject to live-data and risk checks."
        )

    probability, samples = _historical_probability(enriched.iloc[:-1], direction) if direction != "WAIT" else (None, 0)
    enabled = direction != "WAIT" and (probability is not None or allow_low_sample_candidate)
    if direction != "WAIT" and probability is None and not allow_low_sample_candidate:
        reason += f" Only {samples} resolved historical examples; at least {MINIMUM_SAMPLES} are required before a paper setup is enabled."
        direction = "WAIT"
    elif direction != "WAIT" and probability is None:
        reason += f" Historical frequency unavailable: {samples} resolved examples; {MINIMUM_SAMPLES} are required to report it."
    entry_low = entry_high = stop = None
    targets: list[float] = []
    rr = None
    quantity = None
    max_risk = None
    strength = None
    if enabled:
        risk = max(atr, price * 0.001)
        stop = price - risk if direction == "BUY" else price + risk
        targets = [round(price + risk * multiplier * (1 if direction == "BUY" else -1), 2)
                   for multiplier in (1.0, 1.5, 2.0)]
        entry_low = round(price - risk * 0.1, 2)
        entry_high = round(price + risk * 0.1, 2)
        rr = round(abs(targets[1] - price) / abs(price - stop), 2)
        settings = get_settings()
        configured_capital = capital if capital is not None else settings.paper_capital_inr
        configured_risk = risk_percent if risk_percent is not None else settings.paper_risk_percent
        quantity, max_risk = calculate_position_size(
            configured_capital, configured_risk, price, stop,
            daily_allocation_remaining=daily_allocation_remaining,
            direction=direction,
        )
        strength = round(min(95, max(5, probability * 100))) if probability is not None else None
        if quantity < 1:
            enabled = False
            direction = "WAIT"
            reason = "Position size is below one share within remaining paper risk and daily allocation; signal disabled."
    return Opportunity(
        symbol=symbol, company=company, price=price, change_percent=round(change, 2),
        opportunity_score=opportunity_score,
        indicators=indicators, timeframe_trend=trends,
        signal=Signal(direction=direction, enabled=enabled, reason=reason, entry_low=entry_low,
                      entry_high=entry_high, stop_loss=round(stop, 2) if stop is not None else None,
                      targets=targets, risk_reward=rr, probability=probability,
                      sample_size=samples, signal_strength=strength, quantity=quantity,
                      max_risk_inr=round(max_risk, 2) if max_risk is not None else None),
        data=data,
    )


def timeframe_trends(enriched: pd.DataFrame) -> dict[str, str]:
    """Summarize each timeframe using only completed bars from the fetched series."""
    result: dict[str, str] = {"5m": "Unavailable", "15m": "Unavailable", "30m": "Unavailable",
                              "1h": "Unavailable", "1d": "Unavailable"}
    close = enriched["Close"]
    ema20 = enriched["EMA20"]
    ema50 = enriched["EMA50"]
    if pd.notna(ema20.iloc[-1]) and pd.notna(ema50.iloc[-1]):
        result["5m"] = "Bullish" if close.iloc[-1] > ema20.iloc[-1] > ema50.iloc[-1] else (
            "Bearish" if close.iloc[-1] < ema20.iloc[-1] < ema50.iloc[-1] else "Mixed"
        )
    for label, rule in (("15m", "15min"), ("30m", "30min"), ("1h", "1h")):
        bars = enriched.resample(rule, label="right", closed="left").agg(
            {"Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"}
        ).dropna()
        # Exclude the in-progress aggregation bucket; its OHLC isn't final yet.
        if len(bars) and bars.index[-1] > enriched.index[-1]:
            bars = bars.iloc[:-1]
        if len(bars) < 50:
            continue
        closes = bars["Close"]
        fast = closes.ewm(span=20, adjust=False, min_periods=20).mean().iloc[-1]
        slow = closes.ewm(span=50, adjust=False, min_periods=50).mean().iloc[-1]
        last = closes.iloc[-1]
        if pd.notna(fast) and pd.notna(slow):
            result[label] = "Bullish" if last > fast > slow else (
                "Bearish" if last < fast < slow else "Mixed"
            )
    return result
