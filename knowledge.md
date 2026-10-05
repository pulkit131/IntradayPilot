# What Marketdesk can do

Marketdesk is a personal NSE intraday analysis and **paper-trading** workspace. It is not a broker, exchange data terminal, investment adviser, or self-learning AI system.

## Market view and scanner

- Fetches a configured small watchlist of NSE equities and selected index context (NIFTY 50, BANK NIFTY, India VIX).
- Displays candles, volume, selected technical indicators, timeframe trend summaries, and an opportunity score.
- Checks recent completed five-minute bars and fixed EMA/VWAP/RSI/multi-timeframe rules to label a setup BUY, SELL, or WAIT.
- Calculates an ATR-based stop, three target levels, risk/reward, and a suggested paper share quantity when data, sample, and risk checks permit.
- Shows a historical target-before-stop frequency only when the comparable sample requirement is met. It is an uncalibrated historical frequency, not a forecast or guarantee.

The current provider is Yahoo Finance via `yfinance` for supplementary market data. It is not an NSE-authorized real-time feed; data may be delayed, incomplete, unavailable, or subject to provider terms. A missing or stale bar should disable a setup rather than be treated as live truth.

## Paper account and risk controls

Settings store three private, per-user values:

- **Reference paper capital:** used with risk percent to calculate per-trade risk budget.
- **Maximum risk per trade:** percent of reference capital permitted to be lost at the stop.
- **Daily paper allocation:** maximum notional reserved by currently open paper positions.

Example: ₹100,000 reference capital at 0.5% risk gives a ₹500 risk budget per trade. With a ₹5 entry-to-stop distance, risk permits up to 100 shares; a ₹20,000 daily allocation may reduce this further according to entry notional. The amount is a paper limit, not money deposited or invested. Open paper positions reserve allocation until closed, including after the India-local trading day changes.

## Paper journal and performance

- Accepting an enabled setup records a personal paper position in Supabase.
- The app checks completed provider bars against stops/targets during authenticated watchlist scans while the app is active. Bar-only fills are assumptions; same-bar stop/target collisions resolve as stops, and a gap through stop uses a worse assumed open price.
- Manual close remains available in the journal.
- Closed paper trades show simulated P&L, win rate, and profit factor. Brokerage, taxes, slippage, order fills, liquidity, and market impact may not be fully represented.
- No broker order is transmitted.

## Rule evaluation and WAIT diagnostics

The Model health page summarizes compact, per-user observations of BUY/SELL/WAIT for each symbol and completed five-minute bar. It displays resolved counts, raw outcome rate, expectancy in R, date range, strategy version, and pending count. WAIT outcomes show separate hypothetical long and short diagnostics. They are not real positions and never enter journal P&L.

The evaluation data is used to inspect the fixed rules; the app does **not** train a model, change its criteria, or automatically learn from outcomes. It is updated only when an authenticated app scan runs and subsequent provider bars are available. If the page/app is closed, no unattended scan or exit monitor runs.

## Backtest

The Backtest page simulates a fixed EMA/VWAP strategy against the provider's available 15-minute history (roughly 60 days). It reports trade count, win rate, return, maximum drawdown, profit factor, expectancy, average outcomes, per-trade Sharpe, and an equity curve. Costs and bar-based fills are approximations; the simulation is not a prediction, walk-forward ML validation, or proof that the live scanner will perform similarly.

## Accounts and database

- Supabase Auth stores registered accounts. App data uses shared `paper_trades`, `user_settings`, and `signal_observations` tables with `user_id` and row-level security.
- A signed-in user can read/write only that user's journal, settings, and evaluation records.
- There is no app-provided admin directory or login-location collection.
- Apply migrations in order: `backend/migrations/001_personal_data.sql`, then `backend/migrations/002_allocation_and_evaluation.sql`.
- Only a Supabase public anon/publishable key is used by the app. Never put a service-role/secret key in frontend or backend app configuration.

## Suggested way to use it

1. Sign in and confirm Supabase migrations are applied.
2. In **Settings**, choose reference paper capital, risk percent, and daily paper allocation.
3. Review market data freshness and the reason/sample count for any setup. WAIT means do not paper-enter that setup.
4. Accept only enabled setups you want to track; review open/closed simulated positions in **Paper journal**.
5. Leave the signed-in app active during market hours if you want scans, observation resolution, and paper stop/target checks to keep advancing.
6. Compare **Model health** (all observed calls and separate WAIT diagnostics), **Paper journal** (your selected paper trades), and **Backtest** (historical simulation) as different evidence sets.

All outputs are educational decision-support information, not investment advice. Verify provider data and trading decisions independently.
