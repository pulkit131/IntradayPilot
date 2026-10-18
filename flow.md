# Application execution flow

This guide follows a typical user action through the browser, API, and Supabase. The primary implementation is in `frontend/src`, `backend/app`, and `backend/migrations`.

## Startup and authentication

1. Vite serves the React app from `frontend/src/main.tsx`, which renders `App`.
2. `App` calls `initializeAuth` from `frontend/src/auth.ts`.
3. Auth initialization uses frontend `VITE_SUPABASE_*` values when present; otherwise it calls `GET /api/public-config`. The backend returns only the configured project URL and public anon/publishable key.
4. `AuthPage` signs users in or registers them through Supabase Auth. The browser retains the Supabase session.
5. `App` listens for Supabase auth-state changes. For an authenticated user, it calls `refresh` immediately and every 60 seconds while the page is active.

## API authentication and database requests

1. `frontend/src/api.ts` builds requests. `authHeaders` reads the current Supabase access token and sends it as a bearer token.
2. FastAPI endpoints requiring private data depend on `require_user` (`backend/app/auth.py`).
3. `require_user` verifies the bearer token with Supabase Auth's `/auth/v1/user` endpoint and constructs an `AuthenticatedUser`.
4. `backend/app/services/supabase.py:rest_request` calls Supabase PostgREST with the public anon key plus that user's bearer token. Supabase row-level security scopes private rows.
5. Supabase failures become explicit HTTP errors. The browser's `requestError` converts string or structured FastAPI error details to readable UI messages.

## Dashboard refresh and watchlist evaluation

On each `App.refresh`:

- `api.overview()` calls `GET /api/overview`; `market_overview` fetches the NIFTY 50, BANK NIFTY, and India VIX context from the market provider.
- `api.opportunities()` calls authenticated `GET /api/opportunities`; `opportunities` loads the user's settings and open paper positions.
- `opportunities` loads this user's observations for the current strategy. `_resolved_directional_examples` counts only the first resolved target/stop outcome in each contiguous same-direction signal episode, per stock and direction; consecutive five-minute bars are not treated as independent examples.
- For each watchlist symbol, `fetch_history` obtains provider OHLCV data. `analyze` in `backend/app/services/analysis.py` checks completed/fresh bars, indicators, market hours, multi-timeframe trend, the user's resolved examples, and risk sizing. It returns an enabled or disabled BUY/SELL candidate, or WAIT when no technical direction exists.
- `make_observation` in `backend/app/services/evaluation.py` builds compact BUY/SELL/WAIT context for the latest completed bar. A technically valid candidate remains recorded as BUY/SELL in shadow mode even when the sample or fee-adjusted expectancy gate disables entry, so subsequent outcomes can grow the sample; disabled candidates are not tradeable.
- `_record_and_resolve_observations` in `backend/app/main.py` loads pending rows for that symbol, calls `resolve_row` with subsequent provider bars, updates resolved outcomes, and upserts the current observation. The unique key prevents duplicates on repeat refreshes. Newly resolved observations appear in eligibility counts on the next scan.
- `_auto_close_paper_trades` checks subsequent completed five-minute bars against open paper positions, persisting the last processed bar to avoid replaying older prices after a stop has ratcheted. New trades keep the full quantity through Target 1, then trail the stop by one ATR from the best completed-bar extreme, never loosening it and never letting it fall below breakeven. The full position exits at Target 3 or the trailing stop. Stops take precedence on a same-bar collision; trail updates use compare-and-set fields to avoid overwriting a newer state.
- The Model health page displays each symbol's BUY/SELL resolved-episode counts toward 30. Once a direction has at least 30 target/stop outcomes, its historical win rate is evaluated with a 95% Wilson lower bound; entries still require positive expected net P&L after estimated charges.
- When `user_settings.auto_paper_enabled` is true, only enabled BUY/SELL candidates that pass the 30-example and fee-adjusted expectancy gates may be considered. After scanning the entire watchlist, `opportunities` selects the candidate with the highest opportunity score and submits at most one simulated journal row with signal-bar and strategy provenance, provided the account is flat and the daily auto-loss pause is inactive. Sizing uses the available allocation, capped by per-trade risk. The database trigger rechecks opt-in, risk, total open notional, entry hours, and the account-wide single-position limit; a unique key prevents repeated entries for the same symbol/bar/strategy.
- `GET /api/evaluation` calls `evaluation_metrics` to summarize the signed-in user's observations. WAIT long and short diagnostics remain separate from BUY/SELL call results and journal P&L.
- `GET /api/strategy-review` analyzes that user's paginated signal observations and paper journal. It compares median-split indicator buckets only after 30 resolved directional outcomes (and 15 observations per bucket), and flags losing symbol/direction journal groups only after five closed trades. The report is exploratory, read-only, and never changes indicators or strategy rules.
- `GET /api/opportunities` permits a paper candidate only with at least 30 resolved per-account directional episode outcomes for that stock and side, and positive estimated expectancy after round-trip charges using the historical win rate's 95% Wilson lower bound. Automatic entries additionally pause for the rest of the India-local day when realized daily automatic net P&L is at or below zero, or after three consecutive automatic net-loss trades; the pause reason is returned for dashboard display.
- Refresh also loads `GET /api/trades`, `GET /api/performance`, `GET /api/settings`, and `GET /api/universe` for journal, totals, risk limits, and symbols.

New manual and automatic entries are permitted only from 9:30 AM inclusive until 3:15 PM exclusive, Monday through Friday, using Asia/Kolkata time. `analyze` disables new signals outside that window, `create_trade` rejects manual API inserts outside it, and migration 004 repeats the time check in the database trigger. This entry window does not stop later paper exit checks.

Scans, automatic paper entries, evaluation resolution, and simulated paper exits happen only when the authenticated app refresh runs and the provider supplies usable bars. Automatic mode is off by default, can be enabled in Settings, and sends no broker orders. There is no scheduled worker or Vercel cron.

## Settings and sizing

1. The Settings page in `frontend/src/App.tsx` submits reference paper capital, maximum risk percentage, daily paper allocation, and the automatic-paper opt-in through `api.saveSettings`.
2. `PUT /api/settings` validates the request using `UserSettingsUpdate`.
3. The API updates only the signed-in user's `user_settings` row and returns open-position notional used and remaining.
4. `calculate_position_size` in `backend/app/services/risk.py` uses the maximum shares allowed by remaining allocation and configured risk, with estimated Groww charges at the stop included inside that risk budget.
5. `POST /api/trades` repeats the manual-trade budget and single-position checks. The budget trigger, updated by migration 008, enforces stop risk including estimated round-trip charges, allocation, entry hours, automatic opt-in, and one open position across the account inside Postgres.

Reference capital × risk percentage gives the per-trade rupee risk budget. Daily allocation is a separate notional cap. Open positions continue to use allocation across India-local date rollover.

## Paper-trade flow

- The user accepts an enabled setup. `acceptTrade` calls `api.openTrade`, which posts to `POST /api/trades`.
- `create_trade` validates direction/levels, risk, and allocation, then inserts the user-owned row into `paper_trades`.
- Subsequent authenticated watchlist scans keep the full quantity open at Target 1, activate a one-ATR stop trail, and close at Target 3 or the trailing stop. Trail levels ratchet only in the profitable direction. Legacy rows without Target 1 retain their existing single-target behavior. A stop/target collision counts as stop; a gap through stop uses the worse open price.
- A trade can also be closed manually through the journal. `PATCH /api/trades/{trade_id}` calculates P&L and records the exit. These are simulated records only; there is no broker connection/order.
- Closed journal rows preserve gross P&L and estimated Groww charges separately; `pnl` is net of those charges. Performance and calendar totals use net P&L. Migration 008 converts existing closed rows to this representation.
- `GET /api/performance` summarizes closed rows. WAIT diagnostics and signal outcomes do not enter this personal journal.

## Backtesting

`BacktestPage` submits parameters through `api.backtest` to `POST /api/backtest`. `run_backtest` obtains bounded provider history, computes indicators, simulates the fixed EMA/VWAP rules, sizes positions, applies estimated costs, and returns summary metrics plus an equity curve. The result is a historical simulation, separate from ongoing evaluation observations and personal paper trades.

## Data model and migration order

- Migration 001 creates `paper_trades` and `user_settings`, including user-scoped RLS.
- Migration 002 adds daily allocation, its budget trigger, and `signal_observations` with RLS and a deduplication key.
- Migration 003 adds default-off `auto_paper_enabled`, journal provenance/idempotency fields, and database guards for automatic entries.
- Migration 004 adds the weekday 09:30–15:15 IST entry-window check to the database trade trigger.
- Migration 005 adds the account-wide one-open-position check to the database trade trigger.
- Migration 006 adds staged target levels and persistent trailing-stop state, and prevents an active trail from moving backward.
- Migration 007 removes the fixed maximum paper capital, risk percentage, and daily allocation constraints; values must remain positive and finite.
- Migration 008 adds gross P&L and estimated charges columns, converts closed trade P&L to net, and enforces stop risk inclusive of round-trip charge estimates in the database trigger.
- Supabase Auth owns the account identities. App tables are shared tables keyed by `user_id`, not a separate physical table per account.
- No market-bar archive, login-location field, service-role key, or shared public signal write endpoint is used.
