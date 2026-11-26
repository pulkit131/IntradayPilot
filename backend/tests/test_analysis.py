import asyncio
from datetime import datetime, timedelta, timezone

import httpx
import pandas as pd
from pandas.testing import assert_frame_equal

from app.indicators.technical import add_indicators
from app.services.analysis import analyze, entry_window_is_open
from app.services.brokerage import estimate_groww_intraday_charges, net_pnl_after_charges
from app.services.risk import calculate_position_size
from app.services.evaluation import evaluation_metrics, make_observation, resolve_row


def sample_bars(count: int = 260) -> pd.DataFrame:
    index = pd.date_range(
        end=datetime.now(timezone.utc) - timedelta(minutes=5),
        periods=count,
        freq="5min",
    )
    close = pd.Series([100 + i * 0.12 for i in range(count)], index=index)
    return pd.DataFrame({
        "Open": close - 0.03,
        "High": close + 0.15,
        "Low": close - 0.15,
        "Close": close,
        "Volume": 10000,
    }, index=index)


def test_indicators_are_computed_without_future_columns():
    result = add_indicators(sample_bars())
    assert {"EMA20", "EMA50", "EMA100", "EMA200", "VWAP", "RSI", "ATR", "RVOL"} <= set(result)
    assert result.iloc[-1]["EMA20"] < result.iloc[-1]["Close"]
    assert result.iloc[-1]["ATR"] > 0


def test_volume_flow_proxy_is_calculated_from_existing_ohlcv_bars():
    from app.indicators.technical import add_indicators, latest_order_flow

    frame = add_indicators(sample_bars(260))
    result = latest_order_flow(frame)

    assert result["is_proxy"] is True
    assert result["pressure"] in ("Buying pressure", "Selling pressure", "Neutral / mixed")
    assert -1 <= result["volume_imbalance"] <= 1
    assert 0 <= result["close_location"] <= 1


def test_indicator_features_do_not_change_when_future_bars_added():
    frame = sample_bars()
    columns = ["EMA20", "EMA50", "EMA100", "EMA200", "RSI", "MACD", "ATR", "VWAP", "RVOL"]
    full = add_indicators(frame)
    historical = add_indicators(frame.iloc[:-20])
    assert_frame_equal(full.iloc[:-20][columns], historical[columns])


def test_session_guard_uses_nse_local_market_hours():
    assert not entry_window_is_open(datetime(2026, 10, 5, 3, 59, tzinfo=timezone.utc))
    assert entry_window_is_open(datetime(2026, 10, 5, 4, 0, tzinfo=timezone.utc))
    assert entry_window_is_open(datetime(2026, 10, 5, 9, 44, 59, tzinfo=timezone.utc))
    assert not entry_window_is_open(datetime(2026, 10, 5, 9, 45, tzinfo=timezone.utc))
    assert not entry_window_is_open(datetime(2026, 10, 4, 4, 30, tzinfo=timezone.utc))


def test_position_size_respects_configured_risk_budget():
    quantity, max_risk = calculate_position_size(100_000, 0.5, 500, 495)
    charges = estimate_groww_intraday_charges(500, 495, quantity, "BUY")["total"]
    assert quantity < 100
    assert max_risk == quantity * abs(500 - 495) + charges
    assert max_risk <= 500
    assert (quantity + 1) * abs(500 - 495) + estimate_groww_intraday_charges(
        500, 495, quantity + 1, "BUY",
    )["total"] > 500


def test_position_size_obeys_both_risk_and_remaining_daily_allocation():
    quantity, max_risk = calculate_position_size(
        100_000, 0.5, 100, 95, daily_allocation_remaining=300,
    )
    assert quantity == 3
    assert quantity * 100 <= 300
    charges = estimate_groww_intraday_charges(100, 95, quantity, "BUY")["total"]
    assert quantity * 5 + charges == max_risk
    assert max_risk <= 500
    assert calculate_position_size(100_000, 0.5, 100, 95, 0)[0] == 0


def test_groww_intraday_charge_estimate_matches_published_round_trip_example():
    charges = estimate_groww_intraday_charges(100, 100, 100, "BUY")

    assert charges == {
        "brokerage": 20.0,
        "stt": 2.5,
        "exchange_transaction": 0.59,
        "sebi": 0.02,
        "ipft": 0.02,
        "stamp_duty": 0.3,
        "gst": 3.71,
        "total": 27.15,
    }


def test_groww_intraday_charges_apply_buy_and_sell_levies_by_direction():
    buy_then_sell = estimate_groww_intraday_charges(100, 110, 100, "BUY")
    sell_then_buy = estimate_groww_intraday_charges(100, 110, 100, "SELL")

    assert buy_then_sell["stt"] > sell_then_buy["stt"]
    assert buy_then_sell["stamp_duty"] < sell_then_buy["stamp_duty"]
    assert buy_then_sell["total"] != sell_then_buy["total"]


def test_position_size_rejects_zero_stop_distance():
    try:
        calculate_position_size(100_000, 0.5, 500, 500)
    except ValueError as error:
        assert "different" in str(error)
    else:
        raise AssertionError("Expected equal entry and stop to be rejected.")


def _evaluation_frame(*, collision: bool = False) -> pd.DataFrame:
    index = pd.date_range("2026-10-05T04:00:00Z", periods=13, freq="5min")
    frame = pd.DataFrame({
        "Open": [100.0] * len(index),
        "High": [100.5] * len(index),
        "Low": [99.5] * len(index),
        "Close": [100.0] * len(index),
        "Volume": [1000.0] * len(index),
    }, index=index)
    if collision:
        frame.iloc[1, frame.columns.get_loc("High")] = 108
        frame.iloc[1, frame.columns.get_loc("Low")] = 94
    else:
        frame.iloc[1, frame.columns.get_loc("High")] = 108
    return frame


def _observation_row(direction: str = "BUY") -> dict:
    return {
        "direction": direction, "bar_time": "2026-10-05T04:00:00+00:00",
        "entry_price": 100, "stop_loss": 95 if direction == "BUY" else 105,
        "target_price": 107.5 if direction == "BUY" else 92.5,
        "wait_long_stop": 99, "wait_long_target": 101.5,
        "wait_short_stop": 101, "wait_short_target": 98.5,
        "outcome": None, "outcome_r": None,
        "wait_long_outcome": None, "wait_long_r": None,
        "wait_short_outcome": None, "wait_short_r": None,
    }


def test_evaluation_resolves_target_and_conservative_ambiguous_stop():
    frame = _evaluation_frame()
    row = _observation_row()
    assert resolve_row(row, frame) == {
        "outcome": "win", "outcome_r": 1.5, "resolution_status": "resolved",
    }
    ambiguous = resolve_row(row, _evaluation_frame(collision=True))
    assert ambiguous["outcome"] == "loss"
    assert ambiguous["outcome_r"] == -1


def test_wait_observations_keep_independent_hypothetical_diagnostics():
    row = _observation_row("WAIT")
    result = resolve_row(row, _evaluation_frame(collision=True))
    assert result["wait_long_outcome"] == "loss"
    assert result["wait_short_outcome"] == "loss"
    assert result["resolution_status"] == "resolved"
    assert "outcome" not in result


def test_missing_provider_bars_leave_observation_unknown():
    frame = _evaluation_frame()
    frame.iloc[1, frame.columns.get_loc("High")] = 100.5
    frame = frame.drop(index=pd.Timestamp("2026-10-05T04:10:00Z"))
    result = resolve_row(_observation_row(), frame)
    assert result["outcome"] == "unknown"
    assert result["outcome_r"] is None
    assert result["resolution_status"] == "unknown"


def test_observation_payload_is_compact_and_evaluation_metrics_are_separate():
    from types import SimpleNamespace

    frame = _evaluation_frame().iloc[:1]
    opportunity = SimpleNamespace(
        signal=SimpleNamespace(direction="WAIT", stop_loss=None, targets=[]),
        indicators={"ema20": 99, "ema50": 98, "rsi": 60, "atr": 1,
                    "vwap": 99.5, "rvol": 1.2, "macd": 100},
    )
    payload = make_observation("RELIANCE.NS", opportunity, frame)
    assert payload["strategy_version"] == "ema-vwap-rsi-v1"
    assert payload["direction"] == "WAIT"
    assert "bars" not in payload
    assert set(payload["indicator_context"]) == {"ema20", "ema50", "rsi", "atr", "vwap", "rvol"}
    rows = [
        {"strategy_version": "ema-vwap-rsi-v1", "bar_time": "2026-10-05T04:00:00Z",
         "direction": "BUY", "outcome": "win", "outcome_r": 1.5},
        {"strategy_version": "ema-vwap-rsi-v1", "bar_time": "2026-10-05T04:05:00Z",
         "direction": "WAIT", "wait_long_outcome": "loss", "wait_long_r": -1,
         "wait_short_outcome": "timeout", "wait_short_r": 0.2},
        {"strategy_version": "ema-vwap-rsi-v1", "bar_time": "2026-10-05T04:10:00Z",
         "direction": "SELL", "outcome": "unknown", "outcome_r": None,
         "resolution_status": "unknown"},
    ]
    metrics = evaluation_metrics(rows)
    assert metrics["directional"]["resolved_samples"] == 1
    assert metrics["directional"]["observations"] == 2
    assert metrics["directional"]["unknown"] == 1
    assert metrics["directional"]["win_rate"] == 1
    assert metrics["directional"]["decisive_win_rate"] == 1
    assert metrics["directional"]["expectancy_r"] == 1.5
    assert metrics["wait_long"]["resolved_samples"] == 1
    assert metrics["wait_short"]["expectancy_r"] == 0.2
    assert metrics["wait_short"]["timeouts"] == 1
    assert metrics["wait_short"]["decisive_win_rate"] is None
    assert metrics["total_observations"] == 3
    assert metrics["buy_sell_observations"] == 2
    assert metrics["wait_observations"] == 1
    assert metrics["strategy_version"] == "ema-vwap-rsi-v1"


def test_strategy_review_flags_only_supported_exploratory_patterns():
    from app.services.strategy_review import strategy_review

    observations = []
    for index in range(30):
        is_win = index >= 15
        observations.append({
            "strategy_version": "ema-vwap-rsi-v1",
            "direction": "BUY",
            "outcome": "win" if is_win else "loss",
            "outcome_r": 1.5 if is_win else -1,
            "resolution_status": "resolved",
            "entry_price": 100,
            "indicator_context": {
                "rsi": 65 if is_win else 55,
                "rvol": 1.5 if is_win else 0.8,
                "atr": 1.2,
            },
        })
    trades = [
        {"symbol": "RELIANCE.NS", "direction": "BUY", "status": "stop", "pnl": -10}
        for _ in range(5)
    ]

    result = strategy_review(observations, trades)

    assert result["status"] == "exploratory"
    assert result["signal_observations"]["resolved_directional"] == 30
    assert {row["indicator"] for row in result["signal_observations"]["indicator_patterns"]} == {
        "Direction-aligned RSI", "Relative volume",
    }
    assert result["paper_journal"]["net_pnl"] == -50
    assert result["paper_journal"]["weak_spots"] == [{
        "symbol": "RELIANCE.NS", "direction": "BUY", "closed_trades": 5,
        "win_rate": 0.0, "net_pnl": -50,
    }]
    assert "never changes" in result["guardrails"][0]
    assert "in-sample" in result["guardrails"][1]
    assert "unseen data" in result["guardrails"][2]


def test_strategy_review_reports_insufficient_sample_without_indicator_findings():
    from app.services.strategy_review import strategy_review

    result = strategy_review([
        {
            "strategy_version": "ema-vwap-rsi-v1",
            "direction": "BUY",
            "outcome": "loss",
            "outcome_r": -1,
            "resolution_status": "resolved",
            "entry_price": 100,
            "indicator_context": {"rsi": 60, "rvol": 1, "atr": 1},
        }
    ], [])

    assert result["status"] == "insufficient_data"
    assert result["signal_observations"]["indicator_patterns"] == []
    assert result["paper_journal"]["total_trades"] == 0


def test_additive_migration_scopes_observations_and_enforces_trade_budgets():
    from pathlib import Path

    migration = Path("migrations/002_allocation_and_evaluation.sql").read_text()
    assert "unique (user_id, symbol, bar_time, strategy_version)" in migration
    assert "force row level security" in migration.lower()
    assert "grant select, insert, update on public.signal_observations to authenticated" in migration
    assert "auth.uid()" in migration
    assert "enforce_paper_trade_budgets" in migration
    assert "for update" in migration.lower()


def test_observation_persistence_uses_authenticated_upsert_and_resolves_pending(monkeypatch):
    from app.auth import AuthenticatedUser
    from app import main

    calls = []
    pending = {**_observation_row(), "id": 7, "symbol": "RELIANCE.NS",
               "strategy_version": "ema-vwap-rsi-v1", "resolution_status": "pending"}

    async def fake_rest(method, resource, user, *, query=None, payload=None, prefer=None):
        calls.append((method, resource, user.id, query, payload, prefer))
        if method == "GET":
            return [pending]
        if method == "PATCH":
            assert query == {"id": "eq.7"}
            assert payload["outcome"] == "win"
            return None
        if method == "POST":
            assert payload["user_id"] == user.id
            return None
        raise AssertionError(f"Unexpected method {method}")

    monkeypatch.setattr(main, "rest_request", fake_rest)
    user = AuthenticatedUser(id="11111111-1111-4111-8111-111111111111", access_token="user-token")
    observation = {
        "symbol": "RELIANCE.NS", "bar_time": "2026-10-05T04:00:00+00:00",
        "strategy_version": "ema-vwap-rsi-v1", "direction": "WAIT",
        "entry_price": 100, "stop_loss": None, "target_price": None,
        "wait_long_stop": 99, "wait_long_target": 101.5,
        "wait_short_stop": 101, "wait_short_target": 98.5,
        "indicator_context": {},
    }
    asyncio.run(main._record_and_resolve_observations(
        user, "RELIANCE.NS", _evaluation_frame(), observation,
    ))
    assert calls[0][0:3] == ("GET", "signal_observations", user.id)
    assert calls[-1][0:3] == ("POST", "signal_observations", user.id)
    assert calls[-1][3]["on_conflict"] == "user_id,symbol,bar_time,strategy_version"
    assert calls[-1][5] == "resolution=ignore-duplicates,return=minimal"


def test_open_paper_trade_closes_at_stop_on_ambiguous_bar(monkeypatch):
    from app.auth import AuthenticatedUser
    from app import main

    updates = []

    async def fake_rest(method, resource, user, *, query=None, payload=None, prefer=None):
        updates.append((method, resource, query, payload, prefer))
        return [{"id": 10}] if method == "PATCH" else None

    monkeypatch.setattr(main, "rest_request", fake_rest)
    user = AuthenticatedUser(id="11111111-1111-4111-8111-111111111111", access_token="user-token")
    trade = {
        "id": 10,
        "symbol": "RELIANCE.NS",
        "direction": "BUY",
        "entry": 100,
        "stop_loss": 95,
        "target": 107.5,
        "quantity": 2,
        "created_at": "2026-10-05T04:00:00+00:00",
    }
    asyncio.run(main._auto_close_paper_trades(
        user, "RELIANCE.NS", _evaluation_frame(collision=True), [trade],
    ))

    assert len(updates) == 1
    assert updates[0][0:3] == (
        "PATCH", "paper_trades",
        {
            "id": "eq.10", "status": "eq.open", "stop_loss": "eq.95",
            "last_exit_bar_at": "is.null", "select": "*",
        },
    )
    assert updates[0][3]["status"] == "stop"
    assert updates[0][3]["exit_price"] == 95
    assert updates[0][3]["gross_pnl"] == -10
    assert updates[0][3]["estimated_charges"] > 0
    assert updates[0][3]["pnl"] == net_pnl_after_charges(
        -10, updates[0][3]["estimated_charges"],
    )


def test_paper_trade_activates_and_ratchets_full_position_trailing_stop(monkeypatch):
    from app.auth import AuthenticatedUser
    from app import main

    index = pd.date_range(
        end=datetime.now(timezone.utc) - timedelta(minutes=5),
        periods=17,
        freq="5min",
    )
    frame = pd.DataFrame({
        "Open": 100.0,
        "High": 100.2,
        "Low": 99.8,
        "Close": 100.0,
        "Volume": 1000,
    }, index=index)
    frame.loc[index[-3], ["Open", "High", "Low", "Close"]] = [100.8, 101.2, 100.4, 101.0]
    frame.loc[index[-2], ["Open", "High", "Low", "Close"]] = [101.2, 101.8, 101.1, 101.6]
    frame.loc[index[-1], ["Open", "High", "Low", "Close"]] = [101.4, 101.5, 101.0, 101.2]
    trade = {
        "id": 11,
        "symbol": "RELIANCE.NS",
        "direction": "BUY",
        "entry": 100.0,
        "stop_loss": 99.0,
        "target_one": 101.0,
        "target": 102.0,
        "trailing_active": False,
        "trail_extreme": None,
        "quantity": 5,
        "created_at": (index[0] - timedelta(minutes=5)).isoformat(),
    }
    updates = []

    async def fake_rest(method, resource, user, *, query=None, payload=None, prefer=None):
        updates.append((query, payload))
        if "status" in payload:
            return [{**trade, **payload}]
        trade.update(payload)
        return [dict(trade)]

    monkeypatch.setattr(main, "rest_request", fake_rest)
    user = AuthenticatedUser(id="11111111-1111-4111-8111-111111111111", access_token="user-token")
    open_trades = [trade]
    asyncio.run(main._auto_close_paper_trades(user, "RELIANCE.NS", frame, open_trades))

    trail_updates = [payload for _, payload in updates if "trailing_active" in payload]
    assert len(trail_updates) == 2
    assert trail_updates[0]["trailing_active"] is True
    assert trail_updates[0]["stop_loss"] >= trade["entry"]
    assert trail_updates[1]["stop_loss"] > trail_updates[0]["stop_loss"]
    assert trail_updates[1]["trail_extreme"] > trail_updates[0]["trail_extreme"]
    close_payload = updates[-1][1]
    assert close_payload["status"] == "stop"
    assert close_payload["exit_price"] == trail_updates[1]["stop_loss"]
    gross_pnl = (close_payload["exit_price"] - trade["entry"]) * trade["quantity"]
    assert close_payload["gross_pnl"] == gross_pnl
    assert close_payload["estimated_charges"] == estimate_groww_intraday_charges(
        trade["entry"], close_payload["exit_price"], trade["quantity"], trade["direction"],
    )["total"]
    assert close_payload["pnl"] == net_pnl_after_charges(
        gross_pnl, close_payload["estimated_charges"],
    )
    assert open_trades == []


def test_supabase_auth_validates_bearer_with_auth_service(monkeypatch):
    import httpx
    from fastapi.security import HTTPAuthorizationCredentials

    from app import auth
    from app.config import get_settings

    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "public-test-key")
    get_settings.cache_clear()
    real_client = httpx.AsyncClient

    def handler(request):
        assert request.url.path == "/auth/v1/user"
        assert request.headers["authorization"] == "Bearer valid-test-token"
        assert request.headers["apikey"] == "public-test-key"
        return httpx.Response(200, json={"id": "11111111-1111-4111-8111-111111111111"})

    monkeypatch.setattr(
        auth.httpx,
        "AsyncClient",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
    )
    try:
        user = asyncio.run(auth.require_user(
            HTTPAuthorizationCredentials(scheme="Bearer", credentials="valid-test-token")
        ))
        assert user.id == "11111111-1111-4111-8111-111111111111"
        assert user.access_token == "valid-test-token"
    finally:
        get_settings.cache_clear()


def test_personal_journal_endpoint_rejects_missing_bearer(monkeypatch):
    from app.auth import require_user
    from app.config import get_settings
    from app.main import app

    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "public-test-key")
    app.dependency_overrides.pop(require_user, None)
    get_settings.cache_clear()

    async def request_private_endpoint():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.get("/api/trades"), await client.get("/api/evaluation")

    try:
        responses = asyncio.run(request_private_endpoint())
        assert all(response.status_code == 401 for response in responses)
    finally:
        get_settings.cache_clear()


def test_health_reports_missing_supabase_configuration_without_exposing_values(monkeypatch):
    from app.config import Settings
    from app.main import health

    monkeypatch.setattr(
        "app.main.get_settings",
        lambda: Settings(supabase_url="", supabase_anon_key=""),
    )
    result = health()
    assert result == {
        "status": "degraded",
        "mode": "paper-trading-only",
        "supabase_auth_configured": False,
        "supabase_database_configured": False,
    }


def test_public_config_requires_supabase_and_only_returns_public_credentials(monkeypatch):
    from fastapi import HTTPException

    from app.config import Settings
    from app.main import public_config

    monkeypatch.setattr(
        "app.main.get_settings",
        lambda: Settings(
            supabase_url="https://example.supabase.co",
            supabase_anon_key="public-test-key",
        ),
    )
    assert public_config() == {
        "supabase_url": "https://example.supabase.co",
        "supabase_anon_key": "public-test-key",
    }

    monkeypatch.setattr(
        "app.main.get_settings",
        lambda: Settings(supabase_url="", supabase_anon_key=""),
    )
    try:
        public_config()
    except HTTPException as error:
        assert error.status_code == 503
    else:
        raise AssertionError("Expected missing Supabase configuration to fail.")


def test_supabase_rest_error_exposes_safe_database_diagnostic(monkeypatch):
    from fastapi import HTTPException

    from app.auth import AuthenticatedUser
    from app.config import Settings
    from app.services import supabase

    monkeypatch.setattr(
        supabase,
        "get_settings",
        lambda: Settings(
            supabase_url="https://example.supabase.co",
            supabase_anon_key="public-test-key",
        ),
    )
    real_client = httpx.AsyncClient

    def handler(request):
        assert request.headers["authorization"].startswith("Bearer ")
        return httpx.Response(400, json={
            "code": "42703",
            "message": "column user_settings.daily_allocation_inr does not exist",
            "hint": "Apply the database migration.",
        })

    monkeypatch.setattr(
        supabase.httpx,
        "AsyncClient",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
    )
    user = AuthenticatedUser(
        id="11111111-1111-4111-8111-111111111111",
        access_token="user-session-token",
    )

    try:
        asyncio.run(supabase.rest_request("PATCH", "user_settings", user, payload={}))
    except HTTPException as error:
        assert error.status_code == 502
        assert "HTTP 400, code 42703" in error.detail
        assert "daily_allocation_inr does not exist" in error.detail
        assert "Apply the database migration." in error.detail
        assert "user-session-token" not in error.detail
    else:
        raise AssertionError("Expected a rejected Supabase request to be reported.")


def test_stale_data_disables_signal_and_probability():
    frame = sample_bars()
    frame.index = frame.index - timedelta(hours=2)
    result = analyze("TEST.NS", "Test", frame)
    assert result.data.quality == "stale"
    assert result.signal.direction == "WAIT"
    assert result.signal.enabled is False
    assert result.signal.probability is None
    assert result.opportunity_score is None


def test_insufficient_sample_does_not_report_arbitrary_probability():
    result = analyze("TEST.NS", "Test", sample_bars(100))
    assert result.data.quality == "insufficient"
    assert result.signal.direction == "WAIT"
    assert result.signal.probability is None
    assert result.signal.enabled is False


def test_directional_candidate_waits_for_resolved_account_observations(monkeypatch):
    import app.services.analysis as analysis

    original_add_indicators = analysis.add_indicators

    def candidate_indicators(frame):
        enriched = original_add_indicators(frame)
        latest = enriched.index[-1]
        price = float(enriched.at[latest, "Close"])
        enriched.at[latest, "EMA20"] = price - 1
        enriched.at[latest, "EMA50"] = price - 2
        enriched.at[latest, "VWAP"] = price - 3
        enriched.at[latest, "RSI"] = 60
        enriched.at[latest, "ATR"] = 1
        enriched.at[latest, "RVOL"] = 2
        return enriched

    monkeypatch.setattr(analysis, "add_indicators", candidate_indicators)
    monkeypatch.setattr(analysis, "timeframe_trends", lambda frame: {
        "5m": "Bullish", "15m": "Bullish", "30m": "Bullish", "1h": "Bullish", "1d": "Bullish",
    })
    monkeypatch.setattr(analysis, "entry_window_is_open", lambda now=None: True)
    result = analyze(
        "TEST.NS", "Test", sample_bars(),
        historical_outcomes={"BUY": ["win"] * 4 + ["loss"] * 3},
    )

    assert result.signal.direction == "BUY"
    assert result.signal.enabled is False
    assert result.signal.probability is None
    assert result.signal.sample_size == 7
    assert "at least 30 are required" in result.signal.reason
    assert result.historical_samples == {"BUY": 7, "SELL": 0}


def test_candidate_requires_positive_conservative_expectancy_after_estimated_charges(monkeypatch):
    import app.services.analysis as analysis

    original_add_indicators = analysis.add_indicators

    def candidate_indicators(frame):
        enriched = original_add_indicators(frame)
        latest = enriched.index[-1]
        price = float(enriched.at[latest, "Close"])
        enriched.at[latest, "EMA20"] = price - 1
        enriched.at[latest, "EMA50"] = price - 2
        enriched.at[latest, "VWAP"] = price - 3
        enriched.at[latest, "RSI"] = 60
        enriched.at[latest, "ATR"] = 1
        enriched.at[latest, "RVOL"] = 2
        return enriched

    monkeypatch.setattr(analysis, "add_indicators", candidate_indicators)
    monkeypatch.setattr(analysis, "timeframe_trends", lambda frame: {
        "5m": "Bullish", "15m": "Bullish", "30m": "Bullish", "1h": "Bullish", "1d": "Bullish",
    })
    monkeypatch.setattr(analysis, "entry_window_is_open", lambda now=None: True)
    result = analyze(
        "TEST.NS", "Test", sample_bars(),
        historical_outcomes={"BUY": ["win"] * 15 + ["loss"] * 15},
    )

    assert result.signal.direction == "BUY"
    assert result.signal.enabled is False
    assert result.signal.expected_net_pnl_inr is not None
    assert result.signal.expected_net_pnl_inr <= 0
    assert "not positive after estimated Groww charges" in result.signal.reason


def test_candidate_with_strong_history_passes_fee_aware_gate(monkeypatch):
    import app.services.analysis as analysis

    original_add_indicators = analysis.add_indicators

    def candidate_indicators(frame):
        enriched = original_add_indicators(frame)
        latest = enriched.index[-1]
        price = float(enriched.at[latest, "Close"])
        enriched.at[latest, "EMA20"] = price - 1
        enriched.at[latest, "EMA50"] = price - 2
        enriched.at[latest, "VWAP"] = price - 3
        enriched.at[latest, "RSI"] = 60
        enriched.at[latest, "ATR"] = 1
        enriched.at[latest, "RVOL"] = 2
        return enriched

    monkeypatch.setattr(analysis, "add_indicators", candidate_indicators)
    monkeypatch.setattr(analysis, "timeframe_trends", lambda frame: {
        "5m": "Bullish", "15m": "Bullish", "30m": "Bullish", "1h": "Bullish", "1d": "Bullish",
    })
    monkeypatch.setattr(analysis, "entry_window_is_open", lambda now=None: True)
    result = analyze(
        "TEST.NS", "Test", sample_bars(),
        historical_outcomes={"BUY": ["win"] * 27 + ["loss"] * 3},
    )

    assert result.signal.direction == "BUY"
    assert result.signal.enabled is True
    assert result.signal.expected_net_pnl_inr is not None
    assert result.signal.expected_net_pnl_inr > 0


def test_disabled_directional_candidate_is_still_recorded_for_shadow_learning(monkeypatch):
    from types import SimpleNamespace

    import app.services.analysis as analysis
    from app.services.evaluation import make_observation

    original_add_indicators = analysis.add_indicators

    def candidate_indicators(frame):
        enriched = original_add_indicators(frame)
        latest = enriched.index[-1]
        price = float(enriched.at[latest, "Close"])
        enriched.at[latest, "EMA20"] = price - 1
        enriched.at[latest, "EMA50"] = price - 2
        enriched.at[latest, "VWAP"] = price - 3
        enriched.at[latest, "RSI"] = 60
        enriched.at[latest, "ATR"] = 1
        enriched.at[latest, "RVOL"] = 2
        return enriched

    monkeypatch.setattr(analysis, "add_indicators", candidate_indicators)
    monkeypatch.setattr(analysis, "timeframe_trends", lambda frame: {
        "5m": "Bullish", "15m": "Bullish", "30m": "Bullish", "1h": "Bullish", "1d": "Bullish",
    })
    monkeypatch.setattr(analysis, "entry_window_is_open", lambda now=None: True)

    result = analyze("TEST.NS", "Test", sample_bars())
    observation = make_observation("TEST.NS", result, sample_bars())

    assert result.signal.direction == "BUY"
    assert result.signal.enabled is False
    assert observation is not None
    assert observation["direction"] == "BUY"
    assert observation["stop_loss"] is not None
    assert observation["target_price"] is not None


def test_fresh_opportunity_score_stays_within_documented_scale(monkeypatch):
    monkeypatch.setattr("app.services.analysis.entry_window_is_open", lambda now=None: True)
    result = analyze("TEST.NS", "Test", sample_bars())
    assert result.opportunity_score is not None
    assert 0 <= result.opportunity_score <= 100
    assert result.data.quality == "good"


def test_automatic_paper_entry_is_marked_and_skips_any_open_position(monkeypatch):
    from app.auth import AuthenticatedUser
    from app.main import _create_automatic_paper_trade
    from app.schemas import DataStatus, Opportunity, Signal
    from app.services.evaluation import STRATEGY_VERSION

    inserted: list[dict] = []

    async def fake_rest(method, resource, user, *, query=None, payload=None, prefer=None):
        assert method == "POST"
        assert resource == "paper_trades"
        assert query == {"on_conflict": "user_id,symbol,signal_bar_time,strategy_version"}
        assert prefer == "resolution=ignore-duplicates,return=representation"
        inserted.append(payload)
        return [{
            **payload, "id": 1, "status": "open",
            "entry": payload["entry"], "quantity": payload["quantity"],
        }]

    monkeypatch.setattr("app.main.rest_request", fake_rest)
    frame = sample_bars()
    entry = float(frame["Close"].iloc[-1])
    opportunity = Opportunity(
        symbol="TEST.NS", company="Test", price=entry, change_percent=0,
        indicators={}, timeframe_trend={},
        signal=Signal(
            direction="BUY", enabled=True, reason="Test candidate",
            stop_loss=entry - 1, targets=[entry + 1, entry + 1.5, entry + 2],
            quantity=2,
        ),
        data=DataStatus(
            source="test", observed_at=frame.index[-1].to_pydatetime(),
            freshness_minutes=0, quality="good", message="Fresh",
        ),
    )
    user = AuthenticatedUser(
        id="11111111-1111-4111-8111-111111111111",
        access_token="test-user-token",
    )
    opened: list[dict] = []

    created = asyncio.run(_create_automatic_paper_trade(user, opportunity, frame, opened))
    repeated = asyncio.run(_create_automatic_paper_trade(user, opportunity, frame, opened))

    assert created is not None
    assert repeated is None
    assert len(inserted) == 1
    assert inserted[0]["is_automatic"] is True
    assert inserted[0]["target_one"] == entry + 1
    assert inserted[0]["target"] == entry + 2
    assert inserted[0]["strategy_version"] == STRATEGY_VERSION
    assert len(opened) == 1


def test_automatic_entry_skips_existing_position_in_another_symbol(monkeypatch):
    from app.auth import AuthenticatedUser
    from app.main import _create_automatic_paper_trade
    from app.schemas import DataStatus, Opportunity, Signal

    async def fail_if_called(*args, **kwargs):
        raise AssertionError("Should not insert while any account position is open.")

    monkeypatch.setattr("app.main.rest_request", fail_if_called)
    frame = sample_bars()
    entry = float(frame["Close"].iloc[-1])
    opportunity = Opportunity(
        symbol="TEST.NS", company="Test", price=entry, change_percent=0,
        opportunity_score=50, indicators={}, timeframe_trend={},
        signal=Signal(
            direction="BUY", enabled=True, reason="Candidate",
            stop_loss=entry - 1, targets=[entry + 1, entry + 1.5, entry + 2], quantity=2,
        ),
        data=DataStatus(
            source="test", observed_at=frame.index[-1].to_pydatetime(),
            freshness_minutes=0, quality="good", message="Fresh",
        ),
    )
    user = AuthenticatedUser(
        id="11111111-1111-4111-8111-111111111111",
        access_token="test-user-token",
    )
    opened = [{"id": 1, "symbol": "OTHER.NS", "status": "open"}]

    created = asyncio.run(_create_automatic_paper_trade(user, opportunity, frame, opened))

    assert created is None


def test_auto_selection_picks_highest_expected_net_pnl():
    from app.main import _select_automatic_candidate
    from app.schemas import DataStatus, Opportunity, Signal

    def candidate(
        symbol: str, score: int, expected_net_pnl: float,
    ) -> tuple[Opportunity, pd.DataFrame]:
        return (
            Opportunity(
                symbol=symbol, company=symbol, price=100, change_percent=0,
                opportunity_score=score, indicators={}, timeframe_trend={},
                signal=Signal(
                    direction="BUY", enabled=True, reason="Candidate",
                    expected_net_pnl_inr=expected_net_pnl,
                ),
                data=DataStatus(
                    source="test", observed_at=None, freshness_minutes=0,
                    quality="good", message="Fresh",
                ),
            ),
            sample_bars(),
        )

    lower_expectancy = candidate("LOW.NS", 83, 40)
    higher_expectancy = candidate("HIGH.NS", 45, 80)

    assert _select_automatic_candidate([lower_expectancy, higher_expectancy]) is higher_expectancy
    assert _select_automatic_candidate([]) is None


def test_automatic_pause_triggers_after_three_same_day_net_losses():
    from zoneinfo import ZoneInfo

    from app.main import _automatic_pause_reason

    now = datetime(2026, 10, 5, 10, 0, tzinfo=ZoneInfo("Asia/Kolkata"))
    trades = [
        {"status": "stop", "pnl": -20, "closed_at": (now - timedelta(minutes=10)).isoformat()},
        {"status": "stop", "pnl": -5, "closed_at": (now - timedelta(minutes=20)).isoformat()},
        {"status": "manual", "pnl": -1, "closed_at": (now - timedelta(minutes=30)).isoformat()},
    ]

    assert "realized automatic net P&L" in _automatic_pause_reason(trades[:2], now)
    assert "realized automatic net P&L" in _automatic_pause_reason([trades[0]], now)
    profitable_start = {
        "status": "target", "pnl": 100,
        "closed_at": (now - timedelta(minutes=40)).isoformat(),
    }
    assert "3 consecutive net-loss trades" in _automatic_pause_reason(
        [*trades, profitable_start], now,
    )
    assert _automatic_pause_reason([
        *trades[:2],
        profitable_start,
    ], now) is None
    assert _automatic_pause_reason([
        *trades[:2],
        profitable_start,
        {"status": "target", "pnl": 1, "closed_at": (now - timedelta(minutes=30)).isoformat()},
    ], now) is None
    assert _automatic_pause_reason([
        *trades[:2],
        profitable_start,
        {"status": "stop", "pnl": -1, "closed_at": (now - timedelta(days=1)).isoformat()},
    ], now) is None


def test_auto_paper_activation_starts_on_next_weekday_without_backfill():
    from datetime import timezone

    from app.main import _next_auto_paper_start_date

    friday = datetime(2026, 11, 27, 8, 0, tzinfo=timezone.utc)
    monday = datetime(2026, 11, 23, 8, 0, tzinfo=timezone.utc)

    assert _next_auto_paper_start_date(friday) == "2026-11-30"
    assert _next_auto_paper_start_date(monday) == "2026-11-24"


def test_manual_paper_entry_requires_resolved_30_sample_eligibility():
    from app.main import _paper_entry_eligibility

    observations = [
        {
            "symbol": "TATAMOTORS.NS", "direction": "BUY",
            "bar_time": (datetime(2026, 10, 5, 4, 0, tzinfo=timezone.utc) + timedelta(minutes=10 * index)).isoformat(),
            "outcome": "win" if index < 27 else "loss",
        }
        for index in range(30)
    ]

    eligible, reason = _paper_entry_eligibility(
        observations, "TATAMOTORS.NS", "BUY", 100, 95, 107.5, 10,
    )
    assert eligible is True
    assert "30/30" in reason

    eligible, reason = _paper_entry_eligibility(
        observations[:7], "TATAMOTORS.NS", "BUY", 100, 95, 107.5, 10,
    )
    assert eligible is False
    assert "7/30" in reason


def test_historical_examples_count_only_resolved_episode_starts():
    from app.main import _resolved_directional_examples

    start = pd.Timestamp("2026-10-05T04:00:00Z")
    observations = [
        {"symbol": "TEST.NS", "direction": "BUY", "outcome": "win", "bar_time": start.isoformat()},
        {"symbol": "TEST.NS", "direction": "BUY", "outcome": "loss",
         "bar_time": (start + timedelta(minutes=5)).isoformat()},
        {"symbol": "TEST.NS", "direction": "WAIT", "outcome": None,
         "bar_time": (start + timedelta(minutes=10)).isoformat()},
        {"symbol": "TEST.NS", "direction": "BUY", "outcome": "loss",
         "bar_time": (start + timedelta(minutes=15)).isoformat()},
        {"symbol": "TEST.NS", "direction": "SELL", "outcome": None,
         "bar_time": (start + timedelta(minutes=20)).isoformat()},
        {"symbol": "TEST.NS", "direction": "SELL", "outcome": "win",
         "bar_time": (start + timedelta(minutes=25)).isoformat()},
    ]

    assert _resolved_directional_examples(observations) == {
        "TEST.NS": {"BUY": ["win", "loss"], "SELL": []},
    }


def test_backtest_runs_fixed_rule_with_explicit_provider_bars(monkeypatch):
    from app import main
    from app.schemas import BacktestRequest

    frame = sample_bars(240)
    monkeypatch.setattr(main, "fetch_backtest_history", lambda symbol: frame)
    result = main.run_backtest(BacktestRequest(
        symbol="RELIANCE.NS",
        start=frame.index[0].to_pydatetime(),
        end=frame.index[-1].to_pydatetime(),
    ))
    assert result["timeframe"] == "15m"
    assert result["trades"] >= 0
    assert result["final_equity"] > 0
    assert result["equity_curve"][0]["equity"] == 100_000


def test_paper_trade_journal_records_and_closes_with_per_user_settings(monkeypatch):
    from app.auth import AuthenticatedUser, require_user
    from app.main import app

    rows: list[dict] = []
    evaluation_rows = [{
        "strategy_version": "ema-vwap-rsi-v1", "bar_time": "2026-10-05T04:00:00Z",
        "direction": "WAIT", "resolution_status": "resolved",
        "outcome": None, "outcome_r": None,
        "wait_long_outcome": "loss", "wait_long_r": -1,
        "wait_short_outcome": "win", "wait_short_r": 1.5,
    }] + [
        {
            "symbol": "RELIANCE.NS", "strategy_version": "ema-vwap-rsi-v1",
            "bar_time": (datetime(2026, 10, 5, 4, 0, tzinfo=timezone.utc) + timedelta(days=index)).isoformat(),
            "direction": "BUY", "resolution_status": "resolved",
            "outcome": "win" if index < 27 else "loss", "outcome_r": 1.5 if index < 27 else -1,
        }
        for index in range(30)
    ]
    evaluation_rows.extend([
        {
            "symbol": "TCS.NS", "strategy_version": "ema-vwap-rsi-v1",
            "bar_time": (datetime(2026, 10, 5, 5, 0, tzinfo=timezone.utc) + timedelta(minutes=10 * index)).isoformat(),
            "direction": "BUY", "resolution_status": "resolved",
            "outcome": "win", "outcome_r": 1.5,
        }
        for index in range(30)
    ])
    personal_settings: dict[str, dict] = {}
    current_user = {"id": "11111111-1111-4111-8111-111111111111"}

    async def fake_rest(method, resource, user, *, query=None, payload=None, prefer=None):
        if resource == "user_settings":
            if method == "GET":
                return [personal_settings[user.id]] if user.id in personal_settings else []
            if method == "POST":
                personal_settings.setdefault(user.id, {
                    "user_id": user.id,
                    "paper_capital_inr": payload["paper_capital_inr"],
                    "paper_risk_percent": payload["paper_risk_percent"],
                    "daily_allocation_inr": payload["daily_allocation_inr"],
                    "auto_paper_enabled": False,
                })
                return None
            if method == "PATCH":
                personal_settings[user.id].update(payload)
                return [personal_settings[user.id]]
        if resource == "paper_trades":
            user_rows = [row for row in rows if row["user_id"] == user.id]
            if method == "GET":
                if query.get("status") == "eq.open":
                    return [{"entry": row["entry"], "quantity": row["quantity"]}
                            for row in user_rows if row["status"] == "open"]
                if query.get("id"):
                    return [row for row in user_rows if str(row["id"]) == query["id"][3:]][:1]
                if query.get("select") == "status,pnl":
                    return [{"status": row["status"], "pnl": row["pnl"]} for row in user_rows]
                ordered = user_rows[::-1]
                offset = int(query.get("offset", "0"))
                limit = int(query.get("limit", "500"))
                return ordered[offset:offset + limit]
            if method == "POST":
                row = {
                    **payload, "id": len(rows) + 1, "user_id": user.id,
                    "status": "open", "exit_price": None, "pnl": None,
                    "created_at": datetime.now(timezone.utc).isoformat(), "closed_at": None,
                }
                rows.append(row)
                return [row]
            if method == "PATCH":
                row = next((row for row in user_rows if str(row["id"]) == query["id"][3:]
                            and row["status"] == "open"), None)
                if row is None:
                    return []
                row.update(payload)
                return [row]
        if resource == "signal_observations" and method == "GET":
            return evaluation_rows
        raise AssertionError(f"Unexpected Supabase request: {method} {resource}")

    from app import main

    monkeypatch.setattr(main, "rest_request", fake_rest)
    entry_window = {"open": True}
    monkeypatch.setattr(main, "entry_window_is_open", lambda: entry_window["open"])
    app.dependency_overrides[require_user] = lambda: AuthenticatedUser(
        id=current_user["id"], access_token="test-user-token"
    )

    async def exercise_api():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            assert (await client.get("/api/health")).json()["mode"] == "paper-trading-only"
            universe = (await client.get("/api/universe")).json()
            symbols = {item["symbol"] for item in universe}
            assert len(universe) == 19
            assert "TATAMOTORS.NS" not in symbols
            assert {"ETERNAL.NS", "JIOFIN.NS", "NYKAA.NS", "POLICYBZR.NS"} <= symbols
            settings_response = await client.get("/api/settings")
            assert settings_response.status_code == 200
            assert settings_response.json()["paper_capital_inr"] == 100_000
            review_response = await client.get("/api/strategy-review")
            assert review_response.status_code == 200
            assert review_response.json()["status"] == "exploratory"
            assert review_response.json()["paper_journal"]["total_trades"] == 0
            saved = await client.put("/api/settings", json={
                "paper_capital_inr": 200_000, "paper_risk_percent": 0.25,
                "daily_allocation_inr": 1_000,
            })
            assert saved.status_code == 200
            assert saved.json()["paper_risk_percent"] == 0.25
            assert saved.json()["daily_allocation_remaining_inr"] == 1_000
            auto_enabled = await client.put("/api/settings", json={
                "paper_capital_inr": 200_000, "paper_risk_percent": 0.25,
                "daily_allocation_inr": 1_000, "auto_paper_enabled": True,
            })
            assert auto_enabled.status_code == 200
            assert auto_enabled.json()["auto_paper_enabled"] is True
            risk_budget = await client.put("/api/settings", json={
                "paper_capital_inr": 200_000, "paper_risk_percent": 0.25,
                "daily_allocation_inr": 100_000,
            })
            assert risk_budget.status_code == 200
            assert risk_budget.json()["auto_paper_enabled"] is True
            risk_violation = await client.post("/api/trades", json={
                "symbol": "RELIANCE.NS", "direction": "BUY", "entry": 100,
                "stop_loss": 99, "target": 102, "quantity": 501,
                "signal_reason": "Over risk",
            })
            assert risk_violation.status_code == 422
            entry_window["open"] = False
            outside_window = await client.post("/api/trades", json={
                "symbol": "RELIANCE.NS", "direction": "BUY", "entry": 100,
                "stop_loss": 95, "target": 107.5, "quantity": 1,
                "signal_reason": "Outside entry window",
            })
            assert outside_window.status_code == 422
            assert "9:30 AM and 3:15 PM IST" in outside_window.json()["detail"]
            entry_window["open"] = True
            await client.put("/api/settings", json={
                "paper_capital_inr": 200_000, "paper_risk_percent": 0.25,
                "daily_allocation_inr": 1_000,
            })
            high_risk_settings = await client.put("/api/settings", json={
                "paper_capital_inr": 200_000_000, "paper_risk_percent": 150,
                "daily_allocation_inr": 250_000_000,
            })
            assert high_risk_settings.status_code == 200
            assert high_risk_settings.json()["paper_capital_inr"] == 200_000_000
            assert high_risk_settings.json()["paper_risk_percent"] == 150
            restored_settings = await client.put("/api/settings", json={
                "paper_capital_inr": 200_000, "paper_risk_percent": 0.25,
                "daily_allocation_inr": 1_000,
            })
            assert restored_settings.status_code == 200
            invalid_settings = await client.put("/api/settings", json={
                "paper_capital_inr": 0, "paper_risk_percent": -1,
                "daily_allocation_inr": 0,
            })
            assert invalid_settings.status_code == 422

            response = await client.post("/api/trades", json={
                "symbol": "RELIANCE.NS", "direction": "BUY", "entry": 100,
                "stop_loss": 95, "target": 107.5, "quantity": 10,
                "signal_reason": "Test paper setup",
            })
            assert response.status_code == 201
            trade_id = response.json()["id"]
            assert (await client.get("/api/settings")).json()["daily_allocation_remaining_inr"] == 0
            single_position_violation = await client.post("/api/trades", json={
                "symbol": "TCS.NS", "direction": "BUY", "entry": 100,
                "stop_loss": 95, "target": 107.5, "quantity": 1,
                "signal_reason": "Second open position",
            })
            assert single_position_violation.status_code == 409
            assert "Only one open paper position" in single_position_violation.json()["detail"]
            invalid_close = await client.patch(f"/api/trades/{trade_id}", json={
                "status": "target", "exit_price": 102,
            })
            assert invalid_close.status_code == 422
            closed = await client.patch(f"/api/trades/{trade_id}", json={
                "status": "target", "exit_price": 107.5,
            })
            assert closed.status_code == 200
            assert closed.json()["status"] == "target"
            assert closed.json()["gross_pnl"] == 75
            assert closed.json()["estimated_charges"] == estimate_groww_intraday_charges(
                100, 107.5, 10, "BUY",
            )["total"]
            assert closed.json()["pnl"] == net_pnl_after_charges(
                75, closed.json()["estimated_charges"],
            )
            assert (await client.get("/api/performance")).json()["closed_trades"] == 1
            next_position = await client.post("/api/trades", json={
                "symbol": "TCS.NS", "direction": "BUY", "entry": 100,
                "stop_loss": 95, "target": 120, "quantity": 1,
                "signal_reason": "One position after prior close",
            })
            assert next_position.status_code == 201, next_position.json()
            evaluation = (await client.get("/api/evaluation")).json()
            assert evaluation["strategy_version"] == "ema-vwap-rsi-v1"
            assert evaluation["wait_long"]["resolved_samples"] == 1
            assert evaluation["wait_short"]["expectancy_r"] == 1.5

            current_user["id"] = "22222222-2222-4222-8222-222222222222"
            assert (await client.get("/api/trades")).json() == []
            assert (await client.get("/api/settings")).json()["paper_capital_inr"] == 100_000

    try:
        asyncio.run(exercise_api())
    finally:
        app.dependency_overrides.clear()


def test_market_bias_requires_fresh_nifty_and_bank_nifty(monkeypatch):
    from app import main

    observed = datetime.now(timezone.utc) - timedelta(minutes=5)
    monkeypatch.setattr(
        main, "fetch_index",
        lambda symbol: (25000.0, 0.5, observed) if symbol == "^NSEI" else (None, None, None),
    )
    result = main.market_overview()
    assert result.bias == "Mixed"
    assert result.data.quality == "insufficient"
    assert result.indices[0].status == "good"
    assert result.indices[1].status == "unavailable"
