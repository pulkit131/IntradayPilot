from datetime import datetime, timedelta, timezone
import logging
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd
from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from app.auth import AuthenticatedUser, require_user
from app.config import get_settings
from app.providers.yahoo import INDEX_SYMBOLS, SOURCE, UNIVERSE, fetch_backtest_history, fetch_history, fetch_index
from app.schemas import (
    BacktestRequest, DataStatus, MarketIndex, Opportunity, OpportunitiesResponse, Overview,
    PaperTrade, PaperTradeCreate, PaperTradeUpdate, UserSettings, UserSettingsUpdate,
)
from app.services.analysis import (
    MINIMUM_SAMPLES,
    _expected_net_pnl,
    _wilson_lower_bound,
    analyze,
    data_status,
    entry_window_is_open,
    timeframe_trends,
)
from app.services.evaluation import (
    STRATEGY_VERSION, evaluation_metrics, make_observation, resolve_row,
)
from app.services.strategy_review import strategy_review
from app.services.risk import calculate_position_size
from app.services.brokerage import estimate_groww_intraday_charges, net_pnl_after_charges
from app.indicators.technical import add_indicators
from app.services.supabase import rest_request

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)
AUTO_PAPER_LOSS_STREAK_LIMIT = 3
INDIA = ZoneInfo("Asia/Kolkata")


def _next_auto_paper_start_date(now: datetime | None = None) -> str:
    india_today = (now or datetime.now(timezone.utc)).astimezone(INDIA).date()
    start = india_today + timedelta(days=1)
    while start.weekday() >= 5:
        start += timedelta(days=1)
    return start.isoformat()


app = FastAPI(
    title="IntradayPilot API",
    version="0.1.0",
    docs_url="/api/docs",
    redoc_url="/api/redoc",
    openapi_url="/api/openapi.json",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[get_settings().frontend_origin, "http://localhost:5173"],
    allow_methods=["GET", "POST", "PATCH", "PUT", "OPTIONS"],
    allow_headers=["*"],
)


@app.get("/api/health")
def health() -> dict[str, str | bool]:
    settings = get_settings()
    supabase_configured = bool(settings.supabase_url and settings.supabase_anon_key)
    return {
        "status": "ok" if supabase_configured else "degraded",
        "mode": "paper-trading-only",
        "supabase_auth_configured": supabase_configured,
        "supabase_database_configured": supabase_configured,
    }


@app.get("/api/public-config")
def public_config() -> dict[str, str]:
    settings = get_settings()
    if not settings.supabase_url or not settings.supabase_anon_key:
        raise HTTPException(
            status_code=503,
            detail="Supabase authentication is not configured on the backend.",
        )
    return {
        "supabase_url": settings.supabase_url,
        "supabase_anon_key": settings.supabase_anon_key,
    }


async def _user_settings(user: AuthenticatedUser) -> UserSettings:
    settings = get_settings()
    rows = await rest_request(
        "GET", "user_settings", user,
        query={"user_id": f"eq.{user.id}", "select": "paper_capital_inr,paper_risk_percent,daily_allocation_inr,auto_paper_enabled,auto_paper_start_date", "limit": "1"},
    )
    if not rows:
        await rest_request(
            "POST", "user_settings", user,
            query={"on_conflict": "user_id"},
            payload={
                "user_id": user.id,
                "paper_capital_inr": settings.paper_capital_inr,
                "paper_risk_percent": settings.paper_risk_percent,
                "daily_allocation_inr": settings.paper_capital_inr,
                "auto_paper_enabled": False,
                "auto_paper_start_date": None,
            },
            prefer="resolution=ignore-duplicates,return=minimal",
        )
        rows = await rest_request(
            "GET", "user_settings", user,
            query={"user_id": f"eq.{user.id}", "select": "paper_capital_inr,paper_risk_percent,daily_allocation_inr,auto_paper_enabled,auto_paper_start_date", "limit": "1"},
        )
    if not rows:
        raise HTTPException(status_code=502, detail="Could not load personal risk settings.")
    return UserSettings(
        **rows[0],
        trading_day=datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat(),
    )


async def _settings_with_allocation(user: AuthenticatedUser) -> UserSettings:
    settings = await _user_settings(user)
    rows = await rest_request(
        "GET", "paper_trades", user,
        query={"status": "eq.open", "select": "entry,quantity", "limit": "10000"},
    )
    used = sum(float(row["entry"]) * int(row["quantity"]) for row in rows)
    return settings.model_copy(update={
        "daily_allocation_used_inr": round(used, 2),
        "daily_allocation_remaining_inr": round(max(0, settings.daily_allocation_inr - used), 2),
    })


@app.get("/api/settings", response_model=UserSettings)
async def trading_settings(user: AuthenticatedUser = Depends(require_user)) -> UserSettings:
    return await _settings_with_allocation(user)


@app.put("/api/settings", response_model=UserSettings)
async def update_trading_settings(
    payload: UserSettingsUpdate,
    user: AuthenticatedUser = Depends(require_user),
) -> UserSettings:
    current = await _user_settings(user)
    update_payload = payload.model_dump(exclude_none=True)
    if (
        payload.auto_paper_enabled is True
        and (not current.auto_paper_enabled or current.auto_paper_start_date is None)
    ):
        update_payload["auto_paper_start_date"] = _next_auto_paper_start_date()
    elif payload.auto_paper_enabled is False:
        update_payload["auto_paper_start_date"] = None
    rows = await rest_request(
        "PATCH", "user_settings",
        user,
        query={"user_id": f"eq.{user.id}", "select": "paper_capital_inr,paper_risk_percent,daily_allocation_inr,auto_paper_enabled,auto_paper_start_date"},
        payload={**update_payload, "updated_at": datetime.now(timezone.utc).isoformat()},
        prefer="return=representation",
    )
    if not rows:
        raise HTTPException(status_code=502, detail="Could not save personal risk settings.")
    return await _settings_with_allocation(user)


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
async def opportunities(user: AuthenticatedUser = Depends(require_user)) -> OpportunitiesResponse:
    settings = await _settings_with_allocation(user)
    historical_rows = await _fetch_all_rows(
        "signal_observations",
        user,
        select="symbol,direction,outcome,bar_time",
        order="bar_time.asc",
        filters={"strategy_version": f"eq.{STRATEGY_VERSION}"},
    )
    outcomes_by_symbol = _resolved_directional_examples(historical_rows)
    open_trades = await rest_request(
        "GET", "paper_trades", user,
        query={
            "status": "eq.open",
            "select": "id,symbol,direction,entry,stop_loss,target,target_one,trailing_active,trail_extreme,last_exit_bar_at,quantity,created_at",
            "limit": "10000",
        },
    )
    rows: list[Opportunity] = []
    automatic_candidates: list[tuple[Opportunity, pd.DataFrame]] = []
    for symbol, company in UNIVERSE:
        try:
            frame = fetch_history(symbol)
            if frame.empty:
                raise ValueError("Provider returned no bars")
            item = analyze(
                symbol,
                company,
                frame,
                capital=settings.paper_capital_inr,
                risk_percent=settings.paper_risk_percent,
                daily_allocation_remaining=settings.daily_allocation_remaining_inr,
                historical_outcomes=outcomes_by_symbol.get(symbol, {}),
            )
            completed = frame.loc[
                frame.index + pd.Timedelta(minutes=5) <= pd.Timestamp.now(tz="UTC")
            ]
            await _auto_close_paper_trades(user, symbol, completed, open_trades)
            if settings.auto_paper_enabled and item.signal.enabled and item.signal.direction != "WAIT":
                automatic_candidates.append((item, completed))
            observation = make_observation(symbol, item, completed)
            if observation:
                await _record_and_resolve_observations(user, symbol, completed, observation)
            rows.append(item)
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
    pause_reason = (
        await _automatic_paper_pause_reason(user)
        if settings.auto_paper_enabled else None
    )
    if settings.auto_paper_enabled and settings.auto_paper_start_date:
        start_date = datetime.fromisoformat(settings.auto_paper_start_date).date()
        india_today = datetime.now(timezone.utc).astimezone(INDIA).date()
        if india_today < start_date:
            pause_reason = (
                f"Automatic paper trading starts on {start_date.isoformat()} (Asia/Kolkata). "
                "No entries or backfilled trades are created for earlier days."
            )
    selected_candidate = _select_automatic_candidate(automatic_candidates)
    auto_paper_status = None
    if settings.auto_paper_enabled:
        if pause_reason:
            auto_paper_status = pause_reason
        elif open_trades:
            auto_paper_status = (
                "Automatic paper mode is on, but no new trade was opened because one "
                f"position is already open ({open_trades[0]['symbol']})."
            )
        elif selected_candidate is None:
            auto_paper_status = (
                "Automatic paper mode is on. No setup passed the sample, conservative "
                "net-expectancy, data-quality, and risk checks on this scan."
            )
        else:
            selected, selected_frame = selected_candidate
            created = await _create_automatic_paper_trade(
                user, selected, selected_frame, open_trades,
            )
            auto_paper_status = (
                f"Automatic paper trade recorded: {selected.signal.direction} {selected.symbol}."
                if created else
                f"No new trade was recorded for {selected.symbol}; this signal may already "
                "have been processed for this bar."
            )
    return OpportunitiesResponse(
        opportunities=rows,
        updated_at=datetime.now(timezone.utc),
        auto_paper_pause_reason=pause_reason,
        auto_paper_status=auto_paper_status,
    )


def _resolved_directional_examples(
    observations: list[dict[str, Any]],
) -> dict[str, dict[str, list[str]]]:
    """Count one resolved outcome at the start of each contiguous signal episode."""
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in observations:
        symbol = row.get("symbol")
        if isinstance(symbol, str):
            grouped.setdefault(symbol, []).append(row)

    result: dict[str, dict[str, list[str]]] = {}
    for symbol, rows in grouped.items():
        rows.sort(key=lambda row: pd.Timestamp(row["bar_time"]))
        first_in_episode: dict[str, Any] | None = None
        previous_time: pd.Timestamp | None = None
        previous_direction: str | None = None

        def record_episode() -> None:
            if first_in_episode is None:
                return
            direction = first_in_episode.get("direction")
            outcome = first_in_episode.get("outcome")
            if direction in ("BUY", "SELL") and outcome in ("win", "loss"):
                result.setdefault(symbol, {"BUY": [], "SELL": []})[direction].append(outcome)

        for row in rows:
            current_time = pd.Timestamp(row["bar_time"])
            if current_time.tzinfo is None:
                current_time = current_time.tz_localize("UTC")
            direction = row.get("direction")
            local_date = current_time.tz_convert(INDIA).date()
            previous_date = (
                previous_time.tz_convert(INDIA).date()
                if previous_time is not None else None
            )
            continues = (
                direction in ("BUY", "SELL")
                and direction == previous_direction
                and previous_time is not None
                and current_time - previous_time == timedelta(minutes=5)
                and local_date == previous_date
            )
            if not continues:
                record_episode()
                first_in_episode = row if direction in ("BUY", "SELL") else None
            previous_time = current_time
            previous_direction = direction
        record_episode()
    return result


def _paper_entry_eligibility(
    observations: list[dict[str, Any]],
    symbol: str,
    direction: str,
    entry: float,
    stop: float,
    target: float,
    quantity: int,
) -> tuple[bool, str]:
    outcomes_by_symbol = _resolved_directional_examples(observations)
    outcomes = outcomes_by_symbol.get(symbol, {}).get(direction, [])
    sample_size = len(outcomes)
    if sample_size < MINIMUM_SAMPLES:
        return False, (
            f"{symbol.replace('.NS', '')} {direction} has {sample_size}/{MINIMUM_SAMPLES} resolved "
            f"examples. The paper entry threshold is not met."
        )
    wins = sum(outcome == "win" for outcome in outcomes)
    probability = wins / sample_size
    conservative_probability = _wilson_lower_bound(probability, sample_size)
    expected_net_pnl = _expected_net_pnl(
        conservative_probability, entry, stop, target, quantity, direction,
    )
    if expected_net_pnl <= 0:
        return False, (
            f"Conservative historical expectancy is not positive after estimated Groww charges "
            f"({symbol.replace('.NS', '')} {direction}, {conservative_probability:.0%} Wilson bound; "
            f"estimated net expectancy ₹{expected_net_pnl:.2f})."
        )
    return True, (
        f"{symbol.replace('.NS', '')} {direction} is 30/30 resolved examples "
        f"and has positive conservative estimated net expectancy."
    )


def _automatic_pause_reason(
    trades: list[dict[str, Any]],
    now: datetime | None = None,
) -> str | None:
    india_now = (now or datetime.now(timezone.utc)).astimezone(INDIA)
    todays_trades = []
    for trade in trades:
        if trade.get("status") == "open":
            continue
        closed_at = trade.get("closed_at")
        pnl = trade.get("pnl")
        if closed_at is None or pnl is None:
            continue
        timestamp = pd.Timestamp(closed_at)
        if timestamp.tzinfo is None:
            timestamp = timestamp.tz_localize("UTC")
        if timestamp.tz_convert(INDIA).date() == india_now.date():
            todays_trades.append((timestamp, float(pnl)))

    todays_trades.sort(key=lambda item: item[0], reverse=True)
    recent = todays_trades[:AUTO_PAPER_LOSS_STREAK_LIMIT]
    daily_net_pnl = sum(pnl for _, pnl in todays_trades)
    if todays_trades and daily_net_pnl <= 0:
        return (
            f"Automatic paper entries paused for today because realized automatic net P&L "
            f"is ₹{daily_net_pnl:.2f}. The pause resets on the next India trading day."
        )
    if len(recent) == AUTO_PAPER_LOSS_STREAK_LIMIT and all(pnl < 0 for _, pnl in recent):
        return (
            f"Automatic paper entries paused for today after {AUTO_PAPER_LOSS_STREAK_LIMIT} "
            "consecutive net-loss trades. The pause resets on the next India trading day."
        )
    return None


async def _automatic_paper_pause_reason(user: AuthenticatedUser) -> str | None:
    india_now = datetime.now(timezone.utc).astimezone(INDIA)
    start_of_day = india_now.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
    trades = await rest_request(
        "GET", "paper_trades", user,
        query={
            "is_automatic": "eq.true",
            "strategy_version": f"eq.{STRATEGY_VERSION}",
            "status": "neq.open",
            "closed_at": f"gte.{start_of_day.isoformat()}",
            "select": "status,pnl,closed_at",
            "order": "closed_at.desc",
            "limit": "10000",
        },
    )
    return _automatic_pause_reason(trades, india_now)


def _select_automatic_candidate(
    candidates: list[tuple[Opportunity, pd.DataFrame]],
) -> tuple[Opportunity, pd.DataFrame] | None:
    return max(
        candidates,
        key=lambda candidate: (
            candidate[0].signal.expected_net_pnl_inr
            if candidate[0].signal.expected_net_pnl_inr is not None else float("-inf"),
            candidate[0].opportunity_score
            if candidate[0].opportunity_score is not None else -1,
        ),
        default=None,
    )


async def _create_automatic_paper_trade(
    user: AuthenticatedUser,
    opportunity: Opportunity,
    frame: pd.DataFrame,
    open_trades: list[dict[str, Any]],
) -> dict[str, Any] | None:
    signal = opportunity.signal
    if (
        frame.empty
        or not signal.enabled
        or signal.direction == "WAIT"
        or signal.stop_loss is None
        or len(signal.targets) < 3
        or signal.quantity is None
        or signal.quantity < 1
    ):
        return None
    if open_trades:
        return None

    signal_bar_time = frame.index[-1].isoformat()
    rows = await rest_request(
        "POST", "paper_trades", user,
        query={
            "on_conflict": "user_id,symbol,signal_bar_time,strategy_version",
        },
        payload={
            "symbol": opportunity.symbol,
            "direction": signal.direction,
            "entry": float(frame["Close"].iloc[-1]),
            "stop_loss": signal.stop_loss,
            "target": signal.targets[2],
            "target_one": signal.targets[0],
            "trailing_active": False,
            "trail_extreme": None,
            "last_exit_bar_at": signal_bar_time,
            "quantity": signal.quantity,
            "signal_reason": f"Auto-paper · {signal.reason}"[:500],
            "is_automatic": True,
            "signal_bar_time": signal_bar_time,
            "strategy_version": STRATEGY_VERSION,
        },
        prefer="resolution=ignore-duplicates,return=representation",
    )
    if rows:
        open_trades.append(rows[0])
        return rows[0]
    return None


async def _auto_close_paper_trades(
    user: AuthenticatedUser,
    symbol: str,
    frame: pd.DataFrame,
    open_trades: list[dict[str, Any]],
) -> None:
    """Apply conservative stop/target exits from completed bars to paper trades only."""
    if frame.empty:
        return
    enriched = add_indicators(frame)
    for trade in open_trades:
        if trade["symbol"] != symbol:
            continue
        created_at = pd.Timestamp(trade["created_at"])
        if created_at.tzinfo is None:
            created_at = created_at.tz_localize("UTC")
        last_exit_bar_at = trade.get("last_exit_bar_at")
        last_processed = pd.Timestamp(last_exit_bar_at) if last_exit_bar_at else created_at
        if last_processed.tzinfo is None:
            last_processed = last_processed.tz_localize("UTC")
        subsequent = enriched.loc[enriched.index > max(created_at, last_processed)]
        for bar_time, bar in subsequent.iterrows():
            direction = trade["direction"]
            stop = float(trade["stop_loss"])
            target = float(trade["target"])
            target_one = trade.get("target_one")
            trailing_active = bool(trade.get("trailing_active", False))
            if direction == "BUY":
                stop_hit = float(bar["Low"]) <= stop
                target_hit = float(bar["High"]) >= target
                target_one_hit = target_one is not None and float(bar["High"]) >= float(target_one)
            else:
                stop_hit = float(bar["High"]) >= stop
                target_hit = float(bar["Low"]) <= target
                target_one_hit = target_one is not None and float(bar["Low"]) <= float(target_one)

            update_payload: dict[str, Any] | None = None
            if target_one_hit and not trailing_active:
                atr_value = bar.get("ATR")
                if pd.notna(atr_value) and float(atr_value) > 0:
                    atr = float(atr_value)
                    if direction == "BUY":
                        extreme = float(bar["High"])
                        next_stop = max(float(trade["entry"]), stop, extreme - atr)
                    else:
                        extreme = float(bar["Low"])
                        next_stop = min(float(trade["entry"]), stop, extreme + atr)
                    update_payload = {
                        "trailing_active": True,
                        "trail_extreme": extreme,
                        "stop_loss": next_stop,
                    }
            elif trailing_active:
                extreme = float(trade["trail_extreme"])
                atr_value = bar.get("ATR")
                if pd.notna(atr_value) and float(atr_value) > 0:
                    atr = float(atr_value)
                    if direction == "BUY":
                        extreme = max(extreme, float(bar["High"]))
                        next_stop = max(stop, float(trade["entry"]), extreme - atr)
                    else:
                        extreme = min(extreme, float(bar["Low"]))
                        next_stop = min(stop, float(trade["entry"]), extreme + atr)
                    if next_stop != stop or extreme != float(trade["trail_extreme"]):
                        update_payload = {
                            "trailing_active": True,
                            "trail_extreme": extreme,
                            "stop_loss": next_stop,
                        }

            if not stop_hit and not target_hit:
                if update_payload is None:
                    update_payload = {}
                update_payload["last_exit_bar_at"] = bar_time.isoformat()
                if not await _advance_paper_trade_state(user, trade, update_payload):
                    break
                continue

            # If a bar crosses both levels, resolve it as a stop. A gap through
            # the stop uses the worse bar open rather than assuming a better fill.
            if stop_hit:
                status = "stop"
                bar_open = float(bar["Open"])
                exit_price = (
                    min(stop, bar_open) if direction == "BUY"
                    else max(stop, bar_open)
                )
            else:
                status = "target"
                exit_price = target
            pnl = (
                (exit_price - float(trade["entry"])) if direction == "BUY"
                else (float(trade["entry"]) - exit_price)
            ) * int(trade["quantity"])
            estimated_charges = estimate_groww_intraday_charges(
                float(trade["entry"]), exit_price, int(trade["quantity"]), direction,
            )["total"]
            closed = await rest_request(
                "PATCH", "paper_trades", user,
                query={
                    "id": f"eq.{trade['id']}", "status": "eq.open",
                    "stop_loss": f"eq.{trade['stop_loss']}",
                    "last_exit_bar_at": (
                        "is.null" if trade.get("last_exit_bar_at") is None
                        else f"eq.{trade['last_exit_bar_at']}"
                    ),
                    "select": "*",
                },
                payload={
                    "status": status,
                    "exit_price": exit_price,
                    "gross_pnl": pnl,
                    "estimated_charges": estimated_charges,
                    "pnl": net_pnl_after_charges(pnl, estimated_charges),
                    "closed_at": datetime.now(timezone.utc).isoformat(),
                },
                prefer="return=representation",
            )
            if not closed:
                break
            open_trades.remove(trade)
            break


async def _advance_paper_trade_state(
    user: AuthenticatedUser,
    trade: dict[str, Any],
    updates: dict[str, Any],
) -> bool:
    query = {
        "id": f"eq.{trade['id']}",
        "status": "eq.open",
        "stop_loss": f"eq.{trade['stop_loss']}",
        "trailing_active": f"eq.{str(bool(trade.get('trailing_active', False))).lower()}",
        "select": "*",
    }
    last_exit_bar_at = trade.get("last_exit_bar_at")
    query["last_exit_bar_at"] = "is.null" if last_exit_bar_at is None else f"eq.{last_exit_bar_at}"
    current_extreme = trade.get("trail_extreme")
    query["trail_extreme"] = "is.null" if current_extreme is None else f"eq.{current_extreme}"
    updated = await rest_request(
        "PATCH", "paper_trades", user,
        query=query,
        payload=updates,
        prefer="return=representation",
    )
    if updated:
        trade.update(updated[0])
        return True
    return False


async def _record_and_resolve_observations(
    user: AuthenticatedUser, symbol: str, frame: pd.DataFrame, observation: dict[str, Any]
) -> None:
    pending = await rest_request(
        "GET", "signal_observations", user,
        query={
            "symbol": f"eq.{symbol}", "strategy_version": f"eq.{STRATEGY_VERSION}",
            "resolution_status": "eq.pending", "select": "*", "limit": "200",
        },
    )
    for row in pending:
        updates = resolve_row(row, frame)
        if not updates or (
            set(updates) == {"resolution_status"}
            and updates["resolution_status"] == row.get("resolution_status")
        ):
            continue
        await rest_request(
            "PATCH", "signal_observations", user,
            query={"id": f"eq.{row['id']}"},
            payload=updates,
            prefer="return=minimal",
        )
    await rest_request(
        "POST", "signal_observations",
        user,
        query={"on_conflict": "user_id,symbol,bar_time,strategy_version"},
        payload={"user_id": user.id, **observation},
        prefer="resolution=ignore-duplicates,return=minimal",
    )


@app.get("/api/evaluation")
async def paper_evaluation(user: AuthenticatedUser = Depends(require_user)) -> dict[str, Any]:
    rows = await rest_request(
        "GET", "signal_observations", user,
        query={"select": "*", "order": "bar_time.asc", "limit": "10000"},
    )
    return evaluation_metrics(rows)


async def _fetch_all_rows(
    resource: str,
    user: AuthenticatedUser,
    *,
    select: str,
    order: str,
    filters: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    page_size = 500
    rows: list[dict[str, Any]] = []
    offset = 0
    while True:
        page = await rest_request(
            "GET", resource, user,
            query={
                **(filters or {}),
                "select": select,
                "order": order,
                "limit": str(page_size),
                "offset": str(offset),
            },
        )
        rows.extend(page)
        if len(page) < page_size:
            return rows
        offset += page_size


@app.get("/api/strategy-review")
async def get_strategy_review(user: AuthenticatedUser = Depends(require_user)) -> dict[str, Any]:
    observations = await _fetch_all_rows(
        "signal_observations",
        user,
        select="strategy_version,direction,outcome,outcome_r,resolution_status,entry_price,indicator_context",
        order="bar_time.asc",
    )
    trades = await _fetch_all_rows(
        "paper_trades",
        user,
        select="status,pnl",
        order="created_at.asc,id.asc",
    )
    return strategy_review(observations, trades)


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


def _trade_model(row: dict[str, Any]) -> PaperTrade:
    return PaperTrade.model_validate(row)


@app.get("/api/trades", response_model=list[PaperTrade])
async def list_trades(user: AuthenticatedUser = Depends(require_user)) -> list[PaperTrade]:
    rows = await _fetch_all_rows(
        "paper_trades", user, select="*", order="created_at.desc,id.desc",
    )
    return [_trade_model(row) for row in rows]


@app.post("/api/trades", response_model=PaperTrade, status_code=201)
async def create_trade(
    payload: PaperTradeCreate,
    user: AuthenticatedUser = Depends(require_user),
) -> PaperTrade:
    if not entry_window_is_open():
        raise HTTPException(
            status_code=422,
            detail="New paper trades can only be opened between 9:30 AM and 3:15 PM IST on weekdays.",
        )
    if (
        payload.direction == "BUY"
        and (
            not payload.stop_loss < payload.entry < payload.target
            or payload.target_one is not None
            and not payload.entry < payload.target_one < payload.target
        )
    ) or (
        payload.direction == "SELL"
        and (
            not payload.target < payload.entry < payload.stop_loss
            or payload.target_one is not None
            and not payload.target < payload.target_one < payload.entry
        )
    ):
        raise HTTPException(status_code=422, detail="Entry, stop, and target levels do not match the trade direction.")
    settings = await _settings_with_allocation(user)
    if settings.daily_allocation_used_inr > 0:
        raise HTTPException(
            status_code=409,
            detail="Only one open paper position is allowed per account. Close the current position before opening another.",
        )
    quantity, _ = calculate_position_size(
        settings.paper_capital_inr, settings.paper_risk_percent,
        payload.entry, payload.stop_loss, settings.daily_allocation_remaining_inr,
        direction=payload.direction,
    )
    if payload.quantity > quantity:
        raise HTTPException(
            status_code=422,
            detail="Paper trade exceeds the remaining daily allocation or configured per-trade risk limit.",
        )
    historical_rows = await _fetch_all_rows(
        "signal_observations",
        user,
        select="symbol,direction,outcome,bar_time",
        order="bar_time.asc",
        filters={"strategy_version": f"eq.{STRATEGY_VERSION}"},
    )
    eligible, eligibility_reason = _paper_entry_eligibility(
        historical_rows,
        payload.symbol.upper(),
        payload.direction,
        payload.entry,
        payload.stop_loss,
        payload.target,
        payload.quantity,
    )
    if not eligible:
        raise HTTPException(status_code=422, detail=eligibility_reason)
    rows = await rest_request(
        "POST", "paper_trades", user,
        payload={**payload.model_dump(), "symbol": payload.symbol.upper()},
        prefer="return=representation",
    )
    if not rows:
        raise HTTPException(status_code=502, detail="Paper trade was not saved.")
    return _trade_model(rows[0])


@app.patch("/api/trades/{trade_id}", response_model=PaperTrade)
async def close_trade(
    trade_id: int,
    payload: PaperTradeUpdate,
    user: AuthenticatedUser = Depends(require_user),
) -> PaperTrade:
    rows = await rest_request(
        "GET", "paper_trades", user,
        query={"id": f"eq.{trade_id}", "select": "*", "limit": "1"},
    )
    if not rows:
        raise HTTPException(status_code=404, detail="Paper trade not found.")
    row = rows[0]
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
    gross_pnl = ((payload.exit_price - row["entry"]) if row["direction"] == "BUY"
                else (row["entry"] - payload.exit_price)) * row["quantity"]
    estimated_charges = estimate_groww_intraday_charges(
        float(row["entry"]), payload.exit_price, int(row["quantity"]), row["direction"],
    )["total"]
    pnl = net_pnl_after_charges(gross_pnl, estimated_charges)
    updated = await rest_request(
        "PATCH", "paper_trades", user,
        query={"id": f"eq.{trade_id}", "status": "eq.open", "select": "*"},
        payload={
            "status": payload.status,
            "exit_price": payload.exit_price,
            "gross_pnl": gross_pnl,
            "estimated_charges": estimated_charges,
            "pnl": pnl,
            "closed_at": datetime.now(timezone.utc).isoformat(),
        },
        prefer="return=representation",
    )
    if not updated:
        raise HTTPException(status_code=409, detail="Paper trade was already closed.")
    return _trade_model(updated[0])


@app.get("/api/news")
def news() -> dict[str, Any]:
    return {"items": [], "status": "unavailable",
            "message": "No licensed news provider is configured. News headlines and sentiment are not inferred."}


@app.get("/api/performance")
async def performance(user: AuthenticatedUser = Depends(require_user)) -> dict[str, Any]:
    rows = await rest_request(
        "GET", "paper_trades", user,
        query={"select": "status,pnl", "limit": "10000"},
    )
    closed = [row for row in rows if row["status"] != "open"]
    values = [float(row["pnl"]) for row in closed if row["pnl"] is not None]
    wins = sum(value > 0 for value in values)
    losses = sum(value < 0 for value in values)
    gross_profit = sum(value for value in values if value > 0)
    gross_loss = abs(sum(value for value in values if value < 0))
    return {
        "closed_trades": len(closed), "wins": wins, "losses": losses,
        "win_rate": wins / len(values) if values else None,
        "net_pnl": sum(values),
        "profit_factor": gross_profit / gross_loss if gross_loss else None,
        "open_trades": sum(row["status"] == "open" for row in rows),
        "model_metrics": None,
    }
