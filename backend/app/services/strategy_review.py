from collections.abc import Iterable
from typing import Any

from app.services.evaluation import STRATEGY_VERSION

MINIMUM_DIRECTIONAL_SAMPLES = 30
MINIMUM_BUCKET_SAMPLES = 15


def _number(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number and abs(number) != float("inf") else None


def _outcome_stats(rows: list[dict[str, Any]]) -> dict[str, Any]:
    wins = sum(row.get("outcome") == "win" for row in rows)
    losses = sum(row.get("outcome") == "loss" for row in rows)
    outcomes = wins + losses
    r_values = [_number(row.get("outcome_r")) for row in rows]
    resolved_r = [value for value in r_values if value is not None]
    return {
        "resolved_directional": outcomes,
        "wins": wins,
        "losses": losses,
        "win_rate": wins / outcomes if outcomes else None,
        "expectancy_r": sum(resolved_r) / len(resolved_r) if resolved_r else None,
    }


def _feature_rows(rows: list[dict[str, Any]], name: str) -> list[tuple[float, bool]]:
    result = []
    source_key = {
        "aligned_rsi": "rsi",
        "atr_percent": "atr",
    }.get(name, name)
    for row in rows:
        context = row.get("indicator_context")
        if not isinstance(context, dict):
            continue
        entry = _number(row.get("entry_price"))
        value = _number(context.get(source_key))
        if value is None:
            continue
        if name == "atr_percent":
            if entry is None or entry <= 0:
                continue
            value = value / entry * 100
        elif name == "aligned_rsi":
            if row.get("direction") == "SELL":
                value = 100 - value
        result.append((value, row.get("outcome") == "win"))
    return result


def _indicator_patterns(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    patterns = []
    features = (
        ("aligned_rsi", "Direction-aligned RSI"),
        ("rvol", "Relative volume"),
        ("atr_percent", "ATR as a share of entry price"),
    )
    for key, label in features:
        values = sorted(value for value, _ in _feature_rows(rows, key))
        if len(values) < MINIMUM_DIRECTIONAL_SAMPLES:
            continue
        middle = len(values) // 2
        threshold = (values[middle - 1] + values[middle]) / 2 if len(values) % 2 == 0 else values[middle]
        lower = [(value, won) for value, won in _feature_rows(rows, key) if value <= threshold]
        upper = [(value, won) for value, won in _feature_rows(rows, key) if value > threshold]
        if min(len(lower), len(upper)) < MINIMUM_BUCKET_SAMPLES:
            continue
        lower_win_rate = sum(won for _, won in lower) / len(lower)
        upper_win_rate = sum(won for _, won in upper) / len(upper)
        difference = upper_win_rate - lower_win_rate
        if abs(difference) < 0.1:
            continue
        better_group = "higher" if difference > 0 else "lower"
        patterns.append({
            "indicator": label,
            "split_value": round(threshold, 4),
            "lower_samples": len(lower),
            "lower_win_rate": lower_win_rate,
            "higher_samples": len(upper),
            "higher_win_rate": upper_win_rate,
            "difference_percentage_points": difference * 100,
            "observation": (
                f"The {better_group}-value group had a {abs(difference) * 100:.1f} percentage-point "
                "higher in-sample target-first rate."
            ),
            "caution": "Exploratory association only; this split was not tested out of sample.",
        })
    return sorted(
        patterns,
        key=lambda item: abs(item["difference_percentage_points"]),
        reverse=True,
    )


def _journal_stats(trades: Iterable[dict[str, Any]]) -> dict[str, Any]:
    rows = list(trades)
    closed = [row for row in rows if row.get("status") != "open" and _number(row.get("pnl")) is not None]
    values = [_number(row.get("pnl")) for row in closed]
    realized = [value for value in values if value is not None]
    wins = sum(value > 0 for value in realized)
    losses = sum(value < 0 for value in realized)
    gross_profit = sum(value for value in realized if value > 0)
    gross_loss = abs(sum(value for value in realized if value < 0))
    groups: dict[tuple[str, str], list[float]] = {}
    for row in closed:
        pnl = _number(row.get("pnl"))
        symbol = row.get("symbol")
        direction = row.get("direction")
        if pnl is not None and isinstance(symbol, str) and isinstance(direction, str):
            groups.setdefault((symbol, direction), []).append(pnl)
    weak_spots = []
    for (symbol, direction), group in groups.items():
        if len(group) < 5:
            continue
        group_wins = sum(value > 0 for value in group)
        net_pnl = sum(group)
        if net_pnl < 0:
            weak_spots.append({
                "symbol": symbol,
                "direction": direction,
                "closed_trades": len(group),
                "win_rate": group_wins / len(group),
                "net_pnl": net_pnl,
            })
    return {
        "total_trades": len(rows),
        "open_trades": sum(row.get("status") == "open" for row in rows),
        "closed_trades": len(realized),
        "wins": wins,
        "losses": losses,
        "win_rate": wins / len(realized) if realized else None,
        "net_pnl": sum(realized),
        "profit_factor": gross_profit / gross_loss if gross_loss else None,
        "weak_spots": sorted(weak_spots, key=lambda item: item["net_pnl"]),
        "note": "Journal results describe selected simulated positions and are separate from all-signal observations.",
    }


def strategy_review(
    observations: list[dict[str, Any]],
    trades: list[dict[str, Any]],
) -> dict[str, Any]:
    versioned = [
        row for row in observations
        if row.get("strategy_version") == STRATEGY_VERSION
    ]
    directional = [
        row for row in versioned
        if row.get("direction") in ("BUY", "SELL")
        and row.get("outcome") in ("win", "loss")
    ]
    patterns = _indicator_patterns(directional)
    enough_data = len(directional) >= MINIMUM_DIRECTIONAL_SAMPLES
    if not enough_data:
        summary = (
            f"Only {len(directional)} resolved BUY/SELL observations are available; "
            f"at least {MINIMUM_DIRECTIONAL_SAMPLES} are needed for exploratory indicator comparisons."
        )
    elif patterns:
        summary = (
            "Potential indicator/outcome patterns are shown for investigation. "
            "They are in-sample associations, not validated strategy improvements."
        )
    else:
        summary = (
            "There are enough resolved directional observations, but no tested indicator split "
            "shows the minimum 10 percentage-point difference."
        )
    return {
        "strategy_version": STRATEGY_VERSION,
        "status": "exploratory" if enough_data else "insufficient_data",
        "minimum_directional_samples": MINIMUM_DIRECTIONAL_SAMPLES,
        "signal_observations": {
            **_outcome_stats(directional),
            "all_observations": len(versioned),
            "pending": sum(row.get("resolution_status") == "pending" for row in versioned),
            "unknown": sum(row.get("resolution_status") == "unknown" for row in versioned),
            "indicator_patterns": patterns,
        },
        "paper_journal": _journal_stats(trades),
        "summary": summary,
        "guardrails": [
            "This report is read-only and never changes indicators, signals, paper trades, or account settings.",
            "Indicator patterns are exploratory in-sample comparisons, not causal findings or backtest results.",
            "Validate any proposed change on later unseen data, include transaction-cost assumptions, and compare it with the unchanged baseline before adoption.",
        ],
    }
