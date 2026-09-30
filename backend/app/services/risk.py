def calculate_position_size(
    capital: float,
    risk_percent: float,
    entry: float,
    stop_loss: float,
) -> tuple[int, float]:
    if capital <= 0 or risk_percent <= 0 or entry <= 0 or stop_loss <= 0:
        raise ValueError("Capital, risk, entry, and stop loss must be positive.")
    risk_per_share = abs(entry - stop_loss)
    if risk_per_share == 0:
        raise ValueError("Entry and stop loss must be different.")
    max_risk = capital * risk_percent / 100
    return int(max_risk / risk_per_share), max_risk
