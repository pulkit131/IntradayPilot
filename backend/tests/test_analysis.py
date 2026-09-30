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


def test_vercel_uses_writable_ephemeral_database_default(monkeypatch):
    from app.config import default_database_path

    monkeypatch.setenv("VERCEL", "1")
    assert default_database_path() == "/tmp/intradaypilot/trading.db"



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


def test_paper_trade_journal_records_and_closes_without_order_execution(monkeypatch, tmp_path):
    from app.config import get_settings
    from app.main import app

    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "paper-journal.sqlite"))
    get_settings.cache_clear()
    try:
        async def exercise_api():
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                assert (await client.get("/api/health")).json()["mode"] == "paper-trading-only"
                assert len((await client.get("/api/universe")).json()) == 16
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

        asyncio.run(exercise_api())
    finally:
        get_settings.cache_clear()


def test_vercel_settings_uses_writable_ephemeral_sqlite(monkeypatch, tmp_path):
    from app.config import Settings, default_database_path, get_settings
    from app.database import connect

    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.delenv("DATABASE_PATH", raising=False)
    get_settings.cache_clear()
    try:
        assert default_database_path() == "/tmp/intradaypilot/trading.db"
        assert Settings().database_path == "/tmp/intradaypilot/trading.db"
        monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "vercel" / "trading.db"))
        get_settings.cache_clear()
        monkeypatch.setattr("app.main.os.getenv", lambda name, default=None: "1" if name == "VERCEL" else default)
        from app.main import trading_settings
        assert trading_settings()["storage_persistent"] is False
        with connect() as connection:
            connection.execute("SELECT 1")
        assert (tmp_path / "vercel" / "trading.db").exists()
    finally:
        get_settings.cache_clear()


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
