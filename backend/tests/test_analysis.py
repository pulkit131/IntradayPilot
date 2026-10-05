import asyncio
from datetime import datetime, timedelta, timezone

import httpx
import pandas as pd
from pandas.testing import assert_frame_equal

from app.indicators.technical import add_indicators
from app.services.analysis import analyze, market_is_open
from app.services.risk import calculate_position_size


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


def test_indicator_features_do_not_change_when_future_bars_are_added():
    frame = sample_bars()
    columns = ["EMA20", "EMA50", "EMA100", "EMA200", "RSI", "MACD", "ATR", "VWAP", "RVOL"]
    full = add_indicators(frame)
    historical = add_indicators(frame.iloc[:-20])
    assert_frame_equal(full.iloc[:-20][columns], historical[columns])


def test_session_guard_uses_nse_local_market_hours():
    assert market_is_open(datetime(2026, 9, 30, 4, 15, tzinfo=timezone.utc))
    assert not market_is_open(datetime(2026, 9, 30, 10, 0, tzinfo=timezone.utc))


def test_position_size_respects_configured_risk_budget():
    quantity, max_risk = calculate_position_size(100_000, 0.5, 500, 495)
    assert quantity == 100
    assert max_risk == 500
    assert quantity * abs(500 - 495) <= max_risk


def test_position_size_rejects_zero_stop_distance():
    try:
        calculate_position_size(100_000, 0.5, 500, 500)
    except ValueError as error:
        assert "different" in str(error)
    else:
        raise AssertionError("Expected equal entry and stop to be rejected.")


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
            return await client.get("/api/trades")

    try:
        response = asyncio.run(request_private_endpoint())
        assert response.status_code == 401
    finally:
        get_settings.cache_clear()


def test_health_reports_missing_supabase_configuration_without_exposing_values(monkeypatch):
    from app.config import get_settings
    from app.main import health

    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_ANON_KEY", raising=False)
    get_settings.cache_clear()
    try:
        result = health()
        assert result == {
            "status": "degraded",
            "mode": "paper-trading-only",
            "supabase_auth_configured": False,
            "supabase_database_configured": False,
        }
    finally:
        get_settings.cache_clear()


def test_public_config_requires_supabase_and_only_returns_public_credentials(monkeypatch):
    from fastapi import HTTPException

    from app.config import get_settings
    from app.main import public_config

    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "public-test-key")
    get_settings.cache_clear()
    try:
        assert public_config() == {
            "supabase_url": "https://example.supabase.co",
            "supabase_anon_key": "public-test-key",
        }
        monkeypatch.delenv("SUPABASE_URL")
        get_settings.cache_clear()
        try:
            public_config()
        except HTTPException as error:
            assert error.status_code == 503
        else:
            raise AssertionError("Expected missing Supabase configuration to fail.")
    finally:
        get_settings.cache_clear()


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


def test_fresh_opportunity_score_stays_within_documented_scale(monkeypatch):
    monkeypatch.setattr("app.services.analysis.market_is_open", lambda now=None: True)
    result = analyze("TEST.NS", "Test", sample_bars())
    assert result.opportunity_score is not None
    assert 0 <= result.opportunity_score <= 100
    assert result.data.quality == "good"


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
                })
                return None
            if method == "PATCH":
                personal_settings[user.id].update(payload)
                return [personal_settings[user.id]]
        if resource == "paper_trades":
            user_rows = [row for row in rows if row["user_id"] == user.id]
            if method == "GET":
                if query.get("id"):
                    return [row for row in user_rows if str(row["id"]) == query["id"][3:]][:1]
                if query.get("select") == "status,pnl":
                    return [{"status": row["status"], "pnl": row["pnl"]} for row in user_rows]
                return user_rows[-200:][::-1]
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
        raise AssertionError(f"Unexpected Supabase request: {method} {resource}")

    from app import main

    monkeypatch.setattr(main, "rest_request", fake_rest)
    app.dependency_overrides[require_user] = lambda: AuthenticatedUser(
        id=current_user["id"], access_token="test-user-token"
    )

    async def exercise_api():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            assert (await client.get("/api/health")).json()["mode"] == "paper-trading-only"
            assert len((await client.get("/api/universe")).json()) == 16
            settings_response = await client.get("/api/settings")
            assert settings_response.status_code == 200
            assert settings_response.json()["paper_capital_inr"] == 100_000
            saved = await client.put("/api/settings", json={
                "paper_capital_inr": 200_000, "paper_risk_percent": 0.25,
            })
            assert saved.status_code == 200
            assert saved.json()["paper_risk_percent"] == 0.25
            invalid_settings = await client.put("/api/settings", json={
                "paper_capital_inr": 200_000, "paper_risk_percent": 6,
            })
            assert invalid_settings.status_code == 422

            response = await client.post("/api/trades", json={
                "symbol": "RELIANCE.NS", "direction": "BUY", "entry": 100,
                "stop_loss": 95, "target": 107.5, "quantity": 10,
                "signal_reason": "Test paper setup",
            })
            assert response.status_code == 201
            trade_id = response.json()["id"]
            invalid_close = await client.patch(f"/api/trades/{trade_id}", json={
                "status": "target", "exit_price": 102,
            })
            assert invalid_close.status_code == 422
            closed = await client.patch(f"/api/trades/{trade_id}", json={
                "status": "target", "exit_price": 107.5,
            })
            assert closed.status_code == 200
            assert closed.json()["status"] == "target"
            assert closed.json()["pnl"] == 75
            assert (await client.get("/api/performance")).json()["closed_trades"] == 1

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
