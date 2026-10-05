def calculate_position_size(
    capital: float,
    risk_percent: float,
    entry: float,
    stop_loss: float,
    daily_allocation_remaining: float | None = None,
) -> tuple[int, float]:
    if capital <= 0 or risk_percent <= 0 or entry <= 0 or stop_loss <= 0:
        raise ValueError("Capital, risk, entry, and stop loss must be positive.")
    risk_per_share = abs(entry - stop_loss)
    if risk_per_share == 0:
        raise ValueError("Entry and stop loss must be different.")
    max_risk = capital * risk_percent / 100
    risk_limited_quantity = int(max_risk / risk_per_share)
    if daily_allocation_remaining is None:
        quantity = risk_limited_quantity
    else:
        if daily_allocation_remaining < 0:
            raise ValueError("Available daily allocation cannot be negative.")
        allocation_limited_quantity = int(daily_allocation_remaining / entry)
        quantity = min(risk_limited_quantity, allocation_limited_quantity)
    return quantity, min(max_risk, quantity * risk_per_share)
