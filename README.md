# IntradayPilot

A local-first, decision-support dashboard for NSE intraday analysis and paper trading. It does not connect to brokers or place orders.

## Run locally

Requirements: Python 3.11+ and Node.js 20+.

1. Start the API:

   ```powershell
   cd backend
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   Copy-Item ..\.env.example .env
   # Edit .env and set SUPABASE_URL and SUPABASE_ANON_KEY; remove VITE_* entries here
   uvicorn app.main:app --reload
   ```

2. In another terminal, start the web app:

   ```powershell
   cd frontend
   npm install
   Copy-Item ..\.env.example .env.local
   # Edit .env.local and set VITE_SUPABASE_URL and VITE_SUPABASE_ANON_KEY
   npm run dev
   ```

3. Open the URL printed by Vite. The API is available at `http://localhost:8000`; interactive API documentation is at `/docs`.

Alternatively, with Docker Compose installed, set the Supabase environment variables and run `docker compose up --build` from the project root.

Create a Supabase project and run [`backend/migrations/001_personal_data.sql`](./backend/migrations/001_personal_data.sql), [`backend/migrations/002_allocation_and_evaluation.sql`](./backend/migrations/002_allocation_and_evaluation.sql), [`backend/migrations/003_automatic_paper_trading.sql`](./backend/migrations/003_automatic_paper_trading.sql), [`backend/migrations/004_paper_entry_window.sql`](./backend/migrations/004_paper_entry_window.sql), [`backend/migrations/005_single_open_position.sql`](./backend/migrations/005_single_open_position.sql), [`backend/migrations/006_trailing_paper_exits.sql`](./backend/migrations/006_trailing_paper_exits.sql), [`backend/migrations/007_unbounded_paper_settings.sql`](./backend/migrations/007_unbounded_paper_settings.sql), and [`backend/migrations/008_groww_intraday_charges.sql`](./backend/migrations/008_groww_intraday_charges.sql), in order, in its SQL editor before using accounts, the paper journal, evaluation panel, or automatic paper mode. Migration 003 adds the default-off user opt-in and automatic-trade provenance. Migration 004 enforces the weekday 9:30 AM–3:15 PM IST entry window. Migration 005 enforces one open position across the account. Migration 006 adds Target 1 activation and persisted trailing-stop state. Migration 007 removes the fixed upper limits on positive paper capital, risk percentage, and daily allocation. Migration 008 adds estimated broker-charge accounting and charges-aware risk checks.

## Project guides

- [`flow.md`](./flow.md) traces browser actions through frontend functions, API routes, backend services, and Supabase.
- [`knowledge.md`](./knowledge.md) summarizes the app's capabilities, limits, database requirements, and suggested usage.
- [`decisions.md`](./decisions.md) records significant implementation choices and why they were made.

## Vercel deployment

The root [vercel.json](./vercel.json) configures the frontend and FastAPI backend as two Vercel services on one domain. `/api/*` is routed to the backend and everything else to the frontend. The browser uses relative `/api` requests in production, so no service binding is required: the frontend does not make server-side calls to the backend.

Set these Vercel environment variables:

| Variable | Environment | Purpose |
| --- | --- | --- |
| `SUPABASE_URL` | Backend Production/Preview | Optional override for the configured Supabase project URL used to verify user sessions and call the RLS-protected data API. |
| `SUPABASE_ANON_KEY` | Backend Production/Preview | Optional override for the configured public anon/publishable key. Never use a service-role key here. |
| `PAPER_CAPITAL_INR` | Production/Preview | Reference paper capital. |
| `PAPER_RISK_PERCENT` | Production/Preview | Maximum reference paper risk. |
| `MARKET_DATA_MAX_AGE_MINUTES` | Production/Preview | Signal freshness threshold. |

Configure Supabase Auth's site URL and redirect allowlist for the production Vercel domain (and `http://localhost:5173` for local development). Enable email confirmation if desired. The frontend loads Supabase's public URL and anon key from `/api/public-config` at runtime, so frontend build-time `VITE_SUPABASE_*` variables are not required. The key is public by design. The API verifies each bearer token with Supabase, and PostgREST requests use that user's token so database row-level security scopes personal records. Do not expose a service-role key or database password.

The backend includes the project's public URL and publishable key as defaults, so the frontend can initialize authentication without extra Vercel setup. Set `SUPABASE_URL` and `SUPABASE_ANON_KEY` in Vercel only when overriding those defaults. After deployment, open `/api/health`; it should return `"status": "ok"` and both `supabase_auth_configured` and `supabase_database_configured` as `true`. Run migrations 001 through 008 above in order in the matching Supabase project before opening the paper journal, evaluation panel, or enabling automatic paper mode. If `/api/health` itself returns an error, inspect the backend deployment and function logs in Vercel. An older deployment may still display the temporary local-database warning; the current Supabase-backed version does not use Vercel local storage.

## Data and safety

The default provider uses Yahoo Finance via `yfinance` for supplementary historical and intraday data. Availability, latency, coverage, and terms are controlled by that upstream provider; this is **not an NSE-authorized real-time feed**. Data responses identify their provider and observed timestamp. Missing/stale recent five-minute bars, insufficient history, or unavailable indicators disable a setup. New manual and automatic entries are allowed only on weekdays from 9:30 AM (inclusive) until 3:15 PM IST (exclusive); open paper trades can still be monitored and closed outside those hours. All setups require at least 30 resolved historical examples and must pass a conservative, estimated-charge-aware expectancy gate; automatic mode does not bypass the sample requirement.

Successful OHLCV responses are cached in memory for 45 seconds to reduce provider load. Cache entries retain the provider's original bar timestamps; failed refreshes do not fall back to stale bars. New signals require completed five-minute bars during NSE regular-session hours.

The paper workspace records deduplicated BUY/SELL/WAIT observations per signed-in user and completed five-minute bar. Subsequent provider bars evaluate directional calls and separate hypothetical long/short WAIT diagnostics over a same-session 12-bar horizon; missing bars remain unknown and bars crossing both levels count conservatively as a stop. Resolved BUY/SELL target/stop outcomes feed the same-user, same-symbol, same-direction historical sample used for eligibility; WAIT diagnostics, timeouts, pending outcomes, and unknown outcomes do not count toward the 30 target/stop examples. The Model health page shows per-stock BUY/SELL progress toward 30 resolved examples. These records are evaluation evidence, not an ML model and do not change strategy rules. Paper setups require at least 30 resolved outcomes and positive expected net P&L after estimated round-trip Groww charges, evaluated using the 95% Wilson lower confidence bound for the observed target-first rate. This is a conservative filter, not a forecast or guarantee; it can leave no setups eligible. Automatic paper mode additionally pauses new entries for the rest of the India-local day when realized automatic net P&L is zero or below, or after three consecutive automatic net-loss trades. It does not override the weekday 9:30 AM–3:15 PM IST entry window, stale-data, sizing, per-trade-risk, daily-allocation, and one-open-position-per-account checks. When flat and not paused, one eligible candidate with the highest estimated net P&L after charges is selected. The dashboard reports whether an automatic paper trade was recorded or why no entry was made. The authenticated app must remain active for watchlist scans, outcome resolution, and paper stop/target checks; no unattended cron or broker execution is configured. Paper stop/target exits use bar-based assumed prices (a gap through a stop uses the worse bar open), so they are simulations, not guaranteed fills.

The daily paper allocation is a per-user notional cap for currently open paper positions. It is initially set to reference paper capital; open positions reserve their notional, and closing a paper trade releases that amount. Per-trade quantity is additionally limited by the configured risk percentage.

Market levels, indicators, paper trades, and backtests are educational decision-support information, not investment advice. Backtests do not predict live results. Verify data, exchange hours, costs, and position sizes independently. Paper trading only; there is no order execution.

## MVP scope

- Provider-backed NSE watchlist, including newer consumer/financial technology names (Eternal, Jio Financial, Nykaa, and PB Fintech). Each symbol has independent BUY/SELL evidence; new additions begin at 0/30 and must build their own resolved observations before becoming eligible.
- NIFTY 50, BANK NIFTY, and India VIX market context.
- EMA, RSI, MACD, ATR, VWAP, Bollinger Bands, relative volume, pivots, and prior-session levels.
- Multi-timeframe trend checks, a conservative BUY/SELL/WAIT signal, stop and target levels, risk/reward, and risk-based paper position sizing.
- Supabase PostgreSQL paper journal with per-user row-level security, personal risk settings, and opt-in automatic paper entries.
- Paper journal realized P&L deducts estimated NSE intraday Groww brokerage, STT, NSE transaction and IPFT/SEBI fees, stamp duty, and GST. Position sizing includes the estimated round-trip charges at the stop when enforcing the configured risk budget.
- Full-position trailing paper exits: Target 1 activates a one-ATR trail (with a breakeven floor); the full quantity exits at Target 3 or the ratcheting stop.
- Per-user daily paper allocation; share sizing and database trade creation enforce both per-trade risk and open-position notional limits. The allocation day is India-local; positions still open across a rollover continue to reserve notional.
- Compact per-user BUY/SELL/WAIT observations deduplicated by completed five-minute bar and fixed strategy version. Subsequent provider bars resolve target/stop collisions conservatively; WAIT long/short diagnostics are reported separately and never enter journal P&L.
- Read-only strategy improvement review compares sufficiently sampled indicator buckets across resolved directional observations and separately highlights negative symbol/direction groups in the paper journal. Findings are exploratory only; they do not change active rules and require later out-of-sample validation.
- Responsive market dashboard and candlestick/volume/EMA charts.

The opportunity score is a transparent, technical-only heuristic (EMA/VWAP alignment, RSI, relative volume, and ATR); it is not a predicted return and does not yet measure spreads, traded value, sector strength, or news. New paper entries are restricted to weekdays from 9:30 AM inclusive to 3:15 PM IST exclusive. The displayed target-before-stop estimate is an **uncalibrated historical frequency**, not an ML-model probability; it is reported only after at least 30 resolved same-rule examples. Automatic paper mode can collect technically eligible candidates before that point while retaining a null frequency. The paper evaluation panel summarizes fetched-bar evidence for the fixed strategy; it is not an ML model and does not learn or change rules.

The watchlist is automatically scanned when an authenticated user loads the app and by its existing active-page refresh loop (about once per minute). Optional automatic entries, evaluation resolution, and simulated paper stop/target checks therefore only advance when the app is active and the data provider returns later bars. There is no unattended Vercel cron: adding a public database write path would be unsafe with only the public anon key. Paper positions are not broker orders; bar-based stop/target exits are assumed paper fills, and manual close remains available.

The universe is intentionally a small watchlist, not a complete or official NSE security master. News and licensed real-time feeds are not bundled: the MVP reports news as unavailable instead of inventing headlines. The Groww charge estimate uses the rates published on [Groww's pricing page](https://groww.in/pricing), checked 7 October 2026, for a regular NSE intraday equity round trip: brokerage per executed order is ₹20 or 0.1% of order turnover, whichever is lower, with a ₹5 minimum; sell-side STT 0.025%; NSE transaction charge 0.00297%; SEBI and IPFT turnover charges 0.0001% each; buy-side stamp duty 0.003%; and 18% GST on brokerage, NSE transaction, SEBI, and IPFT charges. It assumes one entry order and one exit order, excludes intraday DP charges, slippage and market impact, and is an estimate rather than a broker contract note. Rates can change and other exchanges/order types differ.

The fixed-rule backtest uses only the provider's available 15-minute history (up to roughly 60 days), avoids overnight holds, enters at the next bar open, conservatively resolves stop/target collisions, and applies configurable brokerage/slippage estimates. It is not a walk-forward ML evaluation, has no parameter optimization, and does not model market impact or order-fill uncertainty.

## Configuration

Environment variables (optional):

| Variable | Default | Purpose |
| --- | --- | --- |
| `SUPABASE_URL` | — | Supabase project URL |
| `SUPABASE_ANON_KEY` | — | Supabase public anon/publishable key |
| `FRONTEND_ORIGIN` | `http://localhost:5173` | Allowed local web origin |
| `MARKET_DATA_MAX_AGE_MINUTES` | `20` | Maximum age for signal-eligible five-minute bars |
| `PAPER_CAPITAL_INR` | `100000` | Initial per-user paper capital |
| `PAPER_RISK_PERCENT` | `0.5` | Initial per-user maximum risk per paper trade |
| Daily paper allocation | Reference paper capital | Per-user paper-only daily notional budget; configurable in Settings and stored in `user_settings` |
| `VITE_SUPABASE_URL` | — | Frontend Supabase project URL |
| `VITE_SUPABASE_ANON_KEY` | — | Frontend Supabase public anon/publishable key |

Data can be delayed or unavailable; the application does not silently fall back to stale prices.
