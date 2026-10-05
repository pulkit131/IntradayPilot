from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd

STRATEGY_VERSION = "ema-vwap-rsi-v1"
HORIZON_BARS = 12
BAR_MINUTES = 5
INDIA = ZoneInfo("Asia/Kolkata")


def _finite(value: Any) -> float | None:
    try:
        number = float(value)
        return number if pd.notna(number) else None
    except (TypeError, ValueError):
        return None


def make_observation(symbol: str, opportunity: Any, frame: pd.DataFrame) -> dict[str, Any] | None:
    """Build one compact observation from the latest completed five-minute bar."""
    if frame.empty:
        return None
    timestamp = frame.index[-1]
    entry = _finite(frame["Close"].iloc[-1])
    atr = _finite(opportunity.indicators.get("atr"))
    if entry is None or entry <= 0:
        return None
    distance = max(atr or 0, entry * 0.001)
    direction = opportunity.signal.direction
    stop = _finite(opportunity.signal.stop_loss)
    target = _finite(opportunity.signal.targets[1] if len(opportunity.signal.targets) > 1 else None)
    if direction == "BUY" and (stop is None or target is None):
        stop, target = entry - distance, entry + 1.5 * distance
    elif direction == "SELL" and (stop is None or target is None):
        stop, target = entry + distance, entry - 1.5 * distance
    return {
        "symbol": symbol,
        "bar_time": timestamp.isoformat(),
        "strategy_version": STRATEGY_VERSION,
        "direction": direction,
        "entry_price": entry,
        "stop_loss": stop if direction != "WAIT" else None,
        "target_price": target if direction != "WAIT" else None,
        "wait_long_stop": entry - distance,
        "wait_long_target": entry + 1.5 * distance,
        "wait_short_stop": entry + distance,
        "wait_short_target": entry - 1.5 * distance,
        "indicator_context": {
            key: value for key in ("ema20", "ema50", "rsi", "atr", "vwap", "rvol")
            if (value := _finite(opportunity.indicators.get(key))) is not None
        },
    }


def _classify(frame: pd.DataFrame, row: dict[str, Any], direction: str,
              stop: float, target: float) -> tuple[str | None, float | None]:
    bar_time = pd.Timestamp(row["bar_time"])
    if bar_time.tzinfo is None:
        bar_time = bar_time.tz_localize("UTC")
    local_day = bar_time.tz_convert(INDIA).date()
    future = frame.loc[frame.index > bar_time]
    future = future.loc[[stamp.tz_convert(INDIA).date() == local_day for stamp in future.index]]
    now_local = datetime.now(timezone.utc).astimezone(INDIA)
    if future.empty:
        if now_local.date() > local_day or (
            now_local.date() == local_day and (now_local.hour, now_local.minute) >= (15, 30)
        ):
            return "unknown", None
        return None, None
    entry = float(row["entry_price"])
    risk = abs(entry - stop)
    if risk <= 0:
        return None, None
    previous = bar_time
    for current, bar in future.iloc[:HORIZON_BARS].iterrows():
        # Provider gaps are not interpolated. Data after a gap cannot establish the path.
        if current - previous != timedelta(minutes=BAR_MINUTES):
            return "unknown", None
        previous = current
        if direction == "BUY":
            hit_stop, hit_target = float(bar["Low"]) <= stop, float(bar["High"]) >= target
            sign = 1
        else:
            hit_stop, hit_target = float(bar["High"]) >= stop, float(bar["Low"]) <= target
            sign = -1
        if hit_stop and hit_target:
            return "loss", -1.0
        if hit_stop:
            return "loss", -1.0
        if hit_target:
            return "win", abs(target - entry) / risk
    horizon = future.iloc[:HORIZON_BARS]
    if len(horizon) < HORIZON_BARS:
        if now_local.date() > local_day or (
            now_local.date() == local_day and (now_local.hour, now_local.minute) >= (15, 30)
        ):
            return "unknown", None
        return None, None
    close = float(horizon["Close"].iloc[-1])
    return "timeout", sign * (close - entry) / risk


def resolve_row(row: dict[str, Any], frame: pd.DataFrame) -> dict[str, Any]:
    """Resolve only fully supported same-session OHLC paths; missing paths remain unknown."""
    updates: dict[str, Any] = {}
    if row["direction"] in ("BUY", "SELL"):
        if row.get("outcome") is None and row.get("stop_loss") is not None and row.get("target_price") is not None:
            outcome, multiple = _classify(
                frame, row, row["direction"], float(row["stop_loss"]), float(row["target_price"])
            )
            if outcome:
                updates.update(outcome=outcome, outcome_r=multiple)
    else:
        for prefix, direction in (("wait_long", "BUY"), ("wait_short", "SELL")):
            outcome_key, multiple_key = f"{prefix}_outcome", f"{prefix}_r"
            if row.get(outcome_key) is None:
                outcome, multiple = _classify(
                    frame, row, direction, float(row[f"{prefix}_stop"]), float(row[f"{prefix}_target"])
                )
                if outcome:
                    updates[outcome_key] = outcome
                    updates[multiple_key] = multiple
    outcomes = (
        [updates.get("outcome", row.get("outcome"))] if row["direction"] != "WAIT"
        else [updates.get("wait_long_outcome", row.get("wait_long_outcome")),
              updates.get("wait_short_outcome", row.get("wait_short_outcome"))]
    )
    updates["resolution_status"] = (
        "unknown" if outcomes and all(outcomes) and "unknown" in outcomes
        else "resolved" if all(outcomes) else "pending"
    )
    return updates


def evaluation_metrics(rows: list[dict[str, Any]]) -> dict[str, Any]:
    versioned = [row for row in rows if row.get("strategy_version") == STRATEGY_VERSION]

    def stats(items: list[tuple[str | None, float | None]]) -> dict[str, Any]:
        resolved = [(outcome, multiple) for outcome, multiple in items
                    if outcome and outcome != "unknown"]
        wins = sum(outcome == "win" for outcome, _ in resolved)
        losses = sum(outcome == "loss" for outcome, _ in resolved)
        timeouts = sum(outcome == "timeout" for outcome, _ in resolved)
        multiples = [float(multiple) for _, multiple in resolved if multiple is not None]
        return {
            "observations": len(items),
            "resolved_samples": len(resolved),
            "wins": wins,
            "losses": losses,
            "timeouts": timeouts,
            "unknown": sum(outcome == "unknown" for outcome, _ in items),
            "win_rate": wins / len(resolved) if resolved else None,
            "decisive_win_rate": wins / (wins + losses) if wins + losses else None,
            "expectancy_r": sum(multiples) / len(multiples) if multiples else None,
        }

    directional = stats([
        (row.get("outcome"), row.get("outcome_r"))
        for row in versioned if row.get("direction") in ("BUY", "SELL")
    ])
    wait_long = stats([
        (row.get("wait_long_outcome"), row.get("wait_long_r"))
        for row in versioned if row.get("direction") == "WAIT"
    ])
    wait_short = stats([
        (row.get("wait_short_outcome"), row.get("wait_short_r"))
        for row in versioned if row.get("direction") == "WAIT"
    ])
    dates = [str(row["bar_time"]) for row in versioned if row.get("bar_time")]
    return {
        "strategy_version": STRATEGY_VERSION,
        "date_span": {"start": min(dates) if dates else None, "end": max(dates) if dates else None},
        "directional": directional,
        "wait_long": wait_long,
        "wait_short": wait_short,
        "total_observations": len(versioned),
        "buy_sell_observations": sum(
            row.get("direction") in ("BUY", "SELL") for row in versioned
        ),
        "wait_observations": sum(row.get("direction") == "WAIT" for row in versioned),
        "pending_observations": sum(row.get("resolution_status") == "pending" for row in versioned),
        "unknown_observations": sum(row.get("resolution_status") == "unknown" for row in versioned),
        "note": "Rule-based paper evaluation evidence from fetched provider bars; this is not an ML model and does not learn or change rules.",
    }
