# NSE Intraday Desk

A local-first, decision-support dashboard for NSE intraday analysis and paper trading. It does not connect to brokers or place orders.

## Run locally

Requirements: Python 3.11+ and Node.js 20+.

1. Start the API:

   ```powershell
   cd backend
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   uvicorn app.main:app --reload
   ```

2. In another terminal, start the web app:

   ```powershell
   cd frontend
   npm install
   npm run dev
   ```

3. Open the URL printed by Vite. The API is available at `http://localhost:8000`; interactive API documentation is at `/docs`.

Alternatively, with Docker Compose installed, run `docker compose up --build` from the project root.

## Vercel deployment

The root [vercel.json](./vercel.json) configures the frontend and FastAPI backend as two Vercel services on one domain. `/api/*` is routed to the backend and everything else to the frontend. The browser uses relative `/api` requests in production, so no service binding is required: the frontend does not make server-side calls to the backend.

Set these Vercel environment variables:

| Variable | Environment | Purpose |
| --- | --- | --- |
| `DATABASE_PATH` | Production/Preview | Leave unset on Vercel for writable `/tmp` storage during preview only; Vercel storage is ephemeral. |
| `PAPER_CAPITAL_INR` | Production/Preview | Reference paper capital. |
| `PAPER_RISK_PERCENT` | Production/Preview | Maximum reference paper risk. |
| `MARKET_DATA_MAX_AGE_MINUTES` | Production/Preview | Signal freshness threshold. |

Do not expose a real database secret in the repository. On Vercel, the app automatically uses `/tmp/intradaypilot/trading.db` so the journal routes can run; this storage is temporary, isolated to function instances, and not shared or durable. Use it only to test the UI. Before using this publicly, replace SQLite with a managed PostgreSQL database and add authentication.

## Data and safety

The default provider uses Yahoo Finance via `yfinance` for supplementary historical and intraday data. Availability, latency, coverage, and terms are controlled by that upstream provider; this is **not an NSE-authorized real-time feed**. Data responses identify their provider and observed timestamp. An opportunity is `WAIT` and its signal is disabled when a recent five-minute bar is missing/stale, history is insufficient, or a usable historical setup sample is unavailable. No signal percentage is fabricated: target-before-stop probability is shown only when enough completed historical examples exist for the same rule-based setup.

Successful OHLCV responses are cached in memory for 45 seconds to reduce provider load. Cache entries retain the provider's original bar timestamps; failed refreshes do not fall back to stale bars. New signals require completed five-minute bars during NSE regular-session hours.

Market levels, indicators, paper trades, and backtests are educational decision-support information, not investment advice. Backtests do not predict live results. Verify data, exchange hours, costs, and position sizes independently. Paper trading only; there is no order execution.

## MVP scope

- Liquid NSE large-cap watchlist with provider-backed intraday data.
- NIFTY 50, BANK NIFTY, and India VIX market context.
- EMA, RSI, MACD, ATR, VWAP, Bollinger Bands, relative volume, pivots, and prior-session levels.
- Multi-timeframe trend checks, a conservative BUY/SELL/WAIT signal, stop and target levels, risk/reward, and risk-based paper position sizing.
- SQLite-backed paper trade journal and a basic historical rule backtest.
- Responsive market dashboard and candlestick/volume/EMA charts.

The opportunity score is a transparent, technical-only heuristic (EMA/VWAP alignment, RSI, relative volume, and ATR); it is not a predicted return and does not yet measure spreads, traded value, sector strength, or news. The displayed target-before-stop estimate is an **uncalibrated historical frequency**, not an ML-model probability; a trade is disabled until there are at least 30 resolved same-rule examples. Model training, probability calibration, automated news NLP, regime adaptation, and exchange-grade historical backtesting are not represented as implemented.

The universe is intentionally a small watchlist, not a complete or official NSE security master. News and licensed real-time feeds are not bundled: the MVP reports news as unavailable instead of inventing headlines. The fixed-rule backtest uses only the provider's available 15-minute history (up to roughly 60 days), avoids overnight holds, enters at the next bar open, conservatively resolves stop/target collisions, and applies configurable brokerage/slippage estimates. It is not a walk-forward ML evaluation, has no parameter optimization, and does not model all exchange charges, market impact, or order-fill uncertainty.

## Configuration

Environment variables (optional):

| Variable | Default | Purpose |
| --- | --- | --- |
| `DATABASE_PATH` | `./data/trading.db` | SQLite paper journal path |
| `FRONTEND_ORIGIN` | `http://localhost:5173` | Allowed local web origin |
| `MARKET_DATA_MAX_AGE_MINUTES` | `20` | Maximum age for signal-eligible five-minute bars |
| `PAPER_CAPITAL_INR` | `100000` | Reference capital for paper position sizing |
| `PAPER_RISK_PERCENT` | `0.5` | Maximum reference capital risk per paper trade |

Data can be delayed or unavailable; the application does not silently fall back to stale prices.
