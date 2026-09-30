from datetime import datetime, timezone
import logging
import os
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.database import connect
from app.providers.yahoo import INDEX_SYMBOLS, SOURCE, UNIVERSE, fetch_backtest_history, fetch_history, fetch_index
from app.schemas import (
    BacktestRequest, DataStatus, MarketIndex, Opportunity, OpportunitiesResponse, Overview,
    PaperTrade, PaperTradeCreate, PaperTradeUpdate,
)
from app.services.analysis import analyze, data_status, timeframe_trends
from app.indicators.technical import add_indicators

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI(
    title="NSE Intraday Desk API",
    version="0.1.0",
    docs_url="/api/docs",
    redoc_url="/api/redoc",
    openapi_url="/api/openapi.json",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[get_settings().frontend_origin, "http://localhost:5173"],
    allow_methods=["GET", "POST", "PATCH", "OPTIONS"],
    allow_headers=["*"],
)


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok", "mode": "paper-trading-only"}


@app.get("/api/settings")
def trading_settings() -> dict[str, float | bool]:
    settings = get_settings()
    return {
        "paper_capital_inr": settings.paper_capital_inr,
        "paper_risk_percent": settings.paper_risk_percent,
        "storage_persistent": os.getenv("VERCEL") != "1",
    }


@app.get("/api/overview", response_model=Overview)
def market_overview() -> Overview:
    results: list[MarketIndex] = []
    latest = []
    observations = []
    for name, symbol in INDEX_SYMBOLS:
        try:
            price, change, observed = fetch_index(symbol)
            status = data_status(observed, 210).quality if observed else "unavailable"
        except Exception as exc:
            logger.warning("Index fetch failed for %s: %s", symbol, exc)
            price, change, observed, status = None, None, None, "unavailable"
        results.append(MarketIndex(name=name, symbol=symbol, price=price, change_percent=change, status=status))
        if observed is not None and status == "good":
            observations.append(observed)
        if change is not None and status == "good" and name != "INDIA VIX":
            latest.append(change)
    market_status = "good" if len(latest) == 2 else "insufficient" if latest else "unavailable"
    if len(latest) == 2 and latest[0] > 0 and latest[1] > 0:
        bias, reason = "Bullish", "NIFTY 50 and BANK NIFTY are both positive on the latest fresh provider bars."
    elif len(latest) == 2 and latest[0] < 0 and latest[1] < 0:
        bias, reason = "Bearish", "NIFTY 50 and BANK NIFTY are both negative on the latest fresh provider bars."
    elif latest:
        bias, reason = "Mixed", "Index moves are mixed or incomplete; avoid assuming a directional market."
    else:
        bias, reason = "Unavailable", "Fresh market index data is unavailable; market bias cannot be assessed."
    return Overview(
        indices=results, bias=bias, bias_reason=reason, breadth="Unavailable",
        data=DataStatus(source=SOURCE, observed_at=max(observations) if observations else None,
                        freshness_minutes=max(0.0, (datetime.now(timezone.utc) - max(observations).astimezone(timezone.utc)).total_seconds() / 60) if observations else None, quality=market_status,
                        message="Provider observations shown per index; not exchange-certified real-time data."
                        if market_status == "good" else
                        "Fresh NIFTY 50 and BANK NIFTY data is required to assess market context."
                        if market_status == "insufficient" else "Market data unavailable."),
        updated_at=datetime.now(timezone.utc),
    )


@app.get("/api/opportunities", response_model=OpportunitiesResponse)
def opportunities() -> OpportunitiesResponse:
    rows: list[Opportunity] = []
    for symbol, company in UNIVERSE:
        try:
            frame = fetch_history(symbol)
            if frame.empty:
                raise ValueError("Provider returned no bars")
            rows.append(analyze(symbol, company, frame))
        except Exception as exc:
            logger.warning("Analysis unavailable for %s: %s", symbol, exc)
            rows.append(Opportunity(
                symbol=symbol, company=company, price=None, change_percent=None,
                opportunity_score=None,
                indicators={}, timeframe_trend={},
                signal={"direction": "WAIT", "enabled": False, "reason": "Data unavailable — signal disabled."},
                data={"source": SOURCE, "observed_at": None, "freshness_minutes": None,
                      "quality": "unavailable", "message": "Data unavailable — signal disabled."},
            ))
    rows.sort(key=lambda item: (item.data.quality == "good", item.opportunity_score or 0), reverse=True)
    return OpportunitiesResponse(opportunities=rows[:5], updated_at=datetime.now(timezone.utc))


@app.get("/api/universe")
def stock_universe() -> list[dict[str, str]]:
    return [{"symbol": symbol, "company": company} for symbol, company in UNIVERSE]


@app.get("/api/stocks/{symbol}/bars")
def stock_bars(symbol: str) -> dict[str, Any]:
    normalized = symbol.upper()
    if normalized not in {item[0] for item in UNIVERSE}:
        raise HTTPException(status_code=404, detail="Stock is not in the configured liquid watchlist.")
    try:
        frame = fetch_history(normalized)
        if frame.empty:
            raise HTTPException(status_code=503, detail="Market data unavailable.")
        enriched = add_indicators(frame)
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning("Chart data unavailable for %s: %s", normalized, exc)
        raise HTTPException(status_code=503, detail="Market data unavailable.") from exc
    bars = []
    for timestamp, row in enriched.iterrows():
        values = [row[name] for name in ("Open", "High", "Low", "Close", "Volume")]
        if any(value is None or not float(value) == float(value) for value in values):
            continue
        bars.append({
            "time": int(timestamp.timestamp()),
            "open": float(row["Open"]), "high": float(row["High"]),
            "low": float(row["Low"]), "close": float(row["Close"]),
            "volume": float(row["Volume"]),
            "ema20": float(row["EMA20"]) if row["EMA20"] == row["EMA20"] else None,
            "ema50": float(row["EMA50"]) if row["EMA50"] == row["EMA50"] else None,
            "ema100": float(row["EMA100"]) if row["EMA100"] == row["EMA100"] else None,
            "ema200": float(row["EMA200"]) if row["EMA200"] == row["EMA200"] else None,
            "vwap": float(row["VWAP"]) if row["VWAP"] == row["VWAP"] else None,
        })
    return {"symbol": normalized, "source": SOURCE, "bars": bars}


@app.post("/api/backtest")
def run_backtest(request: BacktestRequest) -> dict[str, Any]:
    normalized = request.symbol.upper()
    if normalized not in {item[0] for item in UNIVERSE}:
        raise HTTPException(status_code=404, detail="Stock is not in the configured liquid watchlist.")
    try:
        frame = fetch_backtest_history(normalized)
    except Exception as exc:
        logger.warning("Backtest data unavailable for %s: %s", normalized, exc)
        raise HTTPException(status_code=503, detail="Backtest data unavailable.") from exc
    if frame.empty:
        raise HTTPException(status_code=503, detail="Backtest data unavailable.")
    start, end = request.start, request.end
    if start.tzinfo is None:
        start = start.replace(tzinfo=ZoneInfo("Asia/Kolkata")).astimezone(timezone.utc)
    if end.tzinfo is None:
        end = end.replace(hour=23, minute=59, second=59, microsecond=999999,
                          tzinfo=ZoneInfo("Asia/Kolkata")).astimezone(timezone.utc)
    if end <= start:
        raise HTTPException(status_code=422, detail="End date must be after start date.")
    frame = frame.loc[(frame.index >= start) & (frame.index <= end)]
    if len(frame) < 60:
        raise HTTPException(status_code=422, detail="At least 60 historical 15-minute bars are required in the selected range.")
    indicators = add_indicators(frame)
    equity = request.initial_capital
    peak = request.initial_capital
    max_drawdown = 0.0
    outcomes: list[float] = []
    curve = [{"time": int(frame.index[0].timestamp()), "equity": round(equity, 2)}]
    i = 1
    while i < len(indicators) - 1:
        row = indicators.iloc[i]
        values = [row[name] for name in ("EMA20", "EMA50", "ATR", "RSI", "VWAP")]
        if any(value != value for value in values):
            i += 1
            continue
        buy = row["Close"] > row["EMA20"] > row["EMA50"] and row["Close"] > row["VWAP"] and 52 <= row["RSI"] <= 72
        sell = row["Close"] < row["EMA20"] < row["EMA50"] and row["Close"] < row["VWAP"] and 28 <= row["RSI"] <= 48
        if not buy and not sell:
            i += 1
            continue
        direction = 1 if buy else -1
        session = indicators.index[i].date()
        if indicators.index[i + 1].date() != session:
            i += 1
            continue
        entry = float(indicators["Open"].iloc[i + 1])
        risk_distance = max(float(row["ATR"]), float(row["Close"]) * 0.001)
        stop = entry - direction * risk_distance
        target = entry + direction * 1.5 * risk_distance
        quantity = int(equity * request.risk_percent / 100 / risk_distance)
        if quantity < 1:
            i += 1
            continue
        exit_price = None
        exit_bar = i + 1
        for j in range(i + 1, min(i + 13, len(indicators) - 1) + 1):
            if indicators.index[j].date() != session:
                break
            exit_bar = j
            bar = indicators.iloc[j]
            stop_hit = float(bar["Low"]) <= stop if direction == 1 else float(bar["High"]) >= stop
            target_hit = float(bar["High"]) >= target if direction == 1 else float(bar["Low"]) <= target
            if stop_hit:
                exit_price, exit_bar = stop, j
                break
            if target_hit:
                exit_price, exit_bar = target, j
                break
        if exit_price is None:
            exit_price = float(indicators["Close"].iloc[exit_bar])
        costs = (entry + exit_price) * quantity * (request.brokerage_percent + request.slippage_percent) / 100
        pnl = direction * (exit_price - entry) * quantity - costs
        equity += pnl
        peak = max(peak, equity)
        max_drawdown = max(max_drawdown, (peak - equity) / peak if peak else 0)
        outcomes.append(pnl)
        curve.append({"time": int(indicators.index[exit_bar].timestamp()), "equity": round(equity, 2)})
        i = exit_bar + 1
    gains = sum(value for value in outcomes if value > 0)
    losses = abs(sum(value for value in outcomes if value < 0))
    winners = sum(value > 0 for value in outcomes)
    avg_gain = gains / winners if winners else 0
    losers = [value for value in outcomes if value < 0]
    avg_loss = sum(losers) / len(losers) if losers else 0
    returns = [value / request.initial_capital for value in outcomes]
    mean_return = sum(returns) / len(returns) if returns else 0
    variance = sum((item - mean_return) ** 2 for item in returns) / max(1, len(returns) - 1)
    sharpe = mean_return / variance**0.5 * len(returns)**0.5 if len(returns) > 1 and variance > 0 else None
    return {
        "symbol": normalized, "source": SOURCE, "timeframe": "15m",
        "date_range": {"start": frame.index[0].isoformat(), "end": frame.index[-1].isoformat()},
        "trades": len(outcomes), "wins": winners, "losses": len(outcomes) - winners,
        "win_rate": winners / len(outcomes) if outcomes else None,
        "average_profit": avg_gain, "average_loss": avg_loss,
        "profit_factor": gains / losses if losses else None,
        "max_drawdown": max_drawdown, "expectancy": sum(outcomes) / len(outcomes) if outcomes else None,
        "sharpe": sharpe,
        "total_return": (equity / request.initial_capital) - 1, "final_equity": equity,
        "equity_curve": curve,
        "validation_note": "Fixed EMA/VWAP rule; no parameter optimization. Signals use bar-close features and enter at the next bar open. Sharpe is per-trade (not annualized). Training/validation model metrics are not calculated.",
    }


def _trade_row(row: Any) -> PaperTrade:
    return PaperTrade(
        id=row["id"], symbol=row["symbol"], direction=row["direction"], entry=row["entry"],
        stop_loss=row["stop_loss"], target=row["target"], quantity=row["quantity"],
        signal_reason=row["signal_reason"], status=row["status"], exit_price=row["exit_price"],
        pnl=row["pnl"], created_at=datetime.fromisoformat(row["created_at"]).replace(tzinfo=timezone.utc),
        closed_at=datetime.fromisoformat(row["closed_at"]).replace(tzinfo=timezone.utc) if row["closed_at"] else None,
    )


@app.get("/api/trades", response_model=list[PaperTrade])
def list_trades() -> list[PaperTrade]:
    with connect() as connection:
        rows = connection.execute("SELECT * FROM paper_trades ORDER BY id DESC LIMIT 200").fetchall()
    return [_trade_row(row) for row in rows]


@app.post("/api/trades", response_model=PaperTrade, status_code=201)
def create_trade(payload: PaperTradeCreate) -> PaperTrade:
    if (payload.direction == "BUY" and not payload.stop_loss < payload.entry < payload.target) or (
        payload.direction == "SELL" and not payload.target < payload.entry < payload.stop_loss
    ):
        raise HTTPException(status_code=422, detail="Entry, stop, and target levels do not match the trade direction.")
    with connect() as connection:
        cursor = connection.execute(
            """INSERT INTO paper_trades(symbol,direction,entry,stop_loss,target,quantity,signal_reason)
               VALUES(?,?,?,?,?,?,?)""",
            (payload.symbol.upper(), payload.direction, payload.entry, payload.stop_loss,
             payload.target, payload.quantity, payload.signal_reason),
        )
        row = connection.execute("SELECT * FROM paper_trades WHERE id=?", (cursor.lastrowid,)).fetchone()
    return _trade_row(row)


@app.patch("/api/trades/{trade_id}", response_model=PaperTrade)
def close_trade(trade_id: int, payload: PaperTradeUpdate) -> PaperTrade:
    with connect() as connection:
        row = connection.execute("SELECT * FROM paper_trades WHERE id=?", (trade_id,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Paper trade not found.")
        if row["status"] != "open":
            raise HTTPException(status_code=409, detail="Paper trade is already closed.")
        if payload.status == "target":
            reached = payload.exit_price >= row["target"] if row["direction"] == "BUY" else payload.exit_price <= row["target"]
            if not reached:
                raise HTTPException(status_code=422, detail="Exit price has not reached the paper target.")
        if payload.status == "stop":
            reached = payload.exit_price <= row["stop_loss"] if row["direction"] == "BUY" else payload.exit_price >= row["stop_loss"]
            if not reached:
                raise HTTPException(status_code=422, detail="Exit price has not reached the paper stop.")
        pnl = ((payload.exit_price - row["entry"]) if row["direction"] == "BUY"
               else (row["entry"] - payload.exit_price)) * row["quantity"]
        connection.execute(
            "UPDATE paper_trades SET status=?,exit_price=?,pnl=?,closed_at=CURRENT_TIMESTAMP WHERE id=?",
            (payload.status, payload.exit_price, pnl, trade_id),
        )
        updated = connection.execute("SELECT * FROM paper_trades WHERE id=?", (trade_id,)).fetchone()
    return _trade_row(updated)


@app.get("/api/news")
def news() -> dict[str, Any]:
    return {"items": [], "status": "unavailable",
            "message": "No licensed news provider is configured. News headlines and sentiment are not inferred."}


@app.get("/api/performance")
def performance() -> dict[str, Any]:
    with connect() as connection:
        rows = connection.execute("SELECT status,pnl FROM paper_trades WHERE status!='open'").fetchall()
        open_count = connection.execute("SELECT COUNT(*) FROM paper_trades WHERE status='open'").fetchone()[0]
    values = [row["pnl"] for row in rows if row["pnl"] is not None]
    wins = sum(value > 0 for value in values)
    losses = sum(value < 0 for value in values)
    gross_profit = sum(value for value in values if value > 0)
    gross_loss = abs(sum(value for value in values if value < 0))
    return {
        "closed_trades": len(values), "wins": wins, "losses": losses,
        "win_rate": wins / len(values) if values else None,
        "net_pnl": sum(values),
        "profit_factor": gross_profit / gross_loss if gross_loss else None,
        "open_trades": open_count,
        "model_metrics": None,
    }
