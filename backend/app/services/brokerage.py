from decimal import Decimal, ROUND_HALF_UP


CENT = Decimal("0.01")
MIN_BROKERAGE_PER_ORDER = Decimal("5")
MAX_BROKERAGE_PER_ORDER = Decimal("20")


def _money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def net_pnl_after_charges(gross_pnl: float, charges: float) -> float:
    return float(_money(Decimal(str(gross_pnl)) - Decimal(str(charges))))


def estimate_groww_intraday_charges(
    entry_price: float,
    exit_price: float,
    quantity: int,
    direction: str,
) -> dict[str, float]:
    """Estimate NSE intraday buy/sell charges using Groww's published tariff."""
    if entry_price <= 0 or exit_price <= 0 or quantity <= 0:
        raise ValueError("Entry, exit, and quantity must be positive.")
    if direction not in ("BUY", "SELL"):
        raise ValueError("Direction must be BUY or SELL.")

    entry = Decimal(str(entry_price)) * quantity
    exit_ = Decimal(str(exit_price)) * quantity
    buy_turnover, sell_turnover = (entry, exit_) if direction == "BUY" else (exit_, entry)
    total_turnover = buy_turnover + sell_turnover
    brokerage = sum(
        (
            max(MIN_BROKERAGE_PER_ORDER, min(MAX_BROKERAGE_PER_ORDER, turnover * Decimal("0.001")))
            for turnover in (entry, exit_)
        ),
        Decimal("0"),
    )
    stt = sell_turnover * Decimal("0.00025")
    exchange_transaction = total_turnover * Decimal("0.0000297")
    sebi = total_turnover * Decimal("0.000001")
    ipft = total_turnover * Decimal("0.000001")
    stamp_duty = buy_turnover * Decimal("0.00003")
    gst = (brokerage + exchange_transaction + sebi + ipft) * Decimal("0.18")
    total = brokerage + stt + exchange_transaction + sebi + ipft + stamp_duty + gst

    return {
        "brokerage": float(_money(brokerage)),
        "stt": float(_money(stt)),
        "exchange_transaction": float(_money(exchange_transaction)),
        "sebi": float(_money(sebi)),
        "ipft": float(_money(ipft)),
        "stamp_duty": float(_money(stamp_duty)),
        "gst": float(_money(gst)),
        "total": float(_money(total)),
    }
