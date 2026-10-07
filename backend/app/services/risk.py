from app.services.brokerage import estimate_groww_intraday_charges


def calculate_position_size(
    capital: float,
    risk_percent: float,
    entry: float,
    stop_loss: float,
    daily_allocation_remaining: float | None = None,
    direction: str = "BUY",
) -> tuple[int, float]:
    if capital <= 0 or risk_percent <= 0 or entry <= 0 or stop_loss <= 0:
        raise ValueError("Capital, risk, entry, and stop loss must be positive.")
    risk_per_share = abs(entry - stop_loss)
    if risk_per_share == 0:
        raise ValueError("Entry and stop loss must be different.")
    max_risk = capital * risk_percent / 100
    if daily_allocation_remaining is not None and daily_allocation_remaining < 0:
        raise ValueError("Available daily allocation cannot be negative.")

    quantity_limit = int(max_risk / risk_per_share)
    if daily_allocation_remaining is not None:
        quantity_limit = min(quantity_limit, int(daily_allocation_remaining / entry))

    lower, upper = 0, quantity_limit
    while lower < upper:
        quantity = (lower + upper + 1) // 2
        charges = estimate_groww_intraday_charges(entry, stop_loss, quantity, direction)["total"]
        total_risk = quantity * risk_per_share + charges
        if total_risk <= max_risk:
            lower = quantity
        else:
            upper = quantity - 1

    quantity = lower
    charges = estimate_groww_intraday_charges(entry, stop_loss, quantity, direction)["total"] if quantity else 0
    return quantity, quantity * risk_per_share + charges
