# What IntradayPilot can do

IntradayPilot is a personal NSE intraday analysis and **paper-trading** workspace. It is not a broker, exchange data terminal, investment adviser, or self-learning AI system.

## Market view and scanner

- Fetches a configured small watchlist of NSE equities and selected index context (NIFTY 50, BANK NIFTY, India VIX).
- The current watchlist excludes Tata Motors and includes Eternal (`ETERNAL.NS`), Jio Financial (`JIOFIN.NS`), Nykaa (`NYKAA.NS`), and PB Fintech (`POLICYBZR.NS`). Each symbol-direction has separate 30-example evidence; observations from another stock never transfer.
- Displays candles, volume, selected technical indicators, timeframe trend summaries, and an opportunity score.
- Checks recent completed five-minute bars and fixed EMA/VWAP/RSI/multi-timeframe rules to label a setup BUY, SELL, or WAIT.
- Calculates an ATR-based stop, three target levels, risk/reward, and a suggested paper share quantity when data and risk checks permit. Every paper setup requires at least 30 resolved historical analogues and positive expected net P&L after estimated round-trip charges, calculated using the observed rate's 95% Wilson lower confidence bound.
- Shows the raw historical target-before-stop frequency only when the comparable sample requirement is met. It is uncalibrated evidence, not a forecast or guarantee; the conservative cost-aware filter may leave no setups eligible.

The current provider is Yahoo Finance via `yfinance` for supplementary market data. It is not an NSE-authorized real-time feed; data may be delayed, incomplete, unavailable, or subject to provider terms. A missing or stale bar should disable a setup rather than be treated as live truth.

## Paper account and risk controls

Settings store four private, per-user values:

- **Reference paper capital:** used with risk percent to calculate per-trade risk budget.
- **Maximum risk per trade:** percent of reference capital permitted to be lost at the stop.
- **Daily paper allocation:** maximum notional available for the open paper position.
- **Automatic paper mode:** optional, default-off switch that selects the one eligible setup with the highest estimated net P&L after charges and enters it into the journal during active app scans, but only while the account has no open position and after the cost-aware historical filter passes. The dashboard reports whether an automatic paper trade was recorded or why no entry was made. A daily automatic net P&L at or below zero, or three consecutive automatic net losses, pauses new automatic entries for the rest of that India-local day. It uses the same sizing and budget controls; no real orders are placed.

All new manual and automatic paper positions are restricted to weekdays from **9:30 AM IST inclusive to 3:15 PM IST exclusive**. This is an entry-only limit: open positions can still be checked and closed on later scans outside those hours.

Example: ₹100,000 reference capital at 0.5% risk gives a ₹500 risk budget per trade. With a ₹5 entry-to-stop distance, gross price risk alone would permit 100 shares; estimated round-trip charges also count toward the risk cap and may reduce the final quantity. A ₹20,000 daily allocation may reduce it further according to entry notional. Position size is the smaller quantity allowed by the fee-inclusive risk limit and available allocation. The amount is a paper limit, not money deposited or invested. Only one paper position may be open per account; it reserves notional until closed, including after the India-local trading day changes.

## Paper journal and performance

- Accepting an enabled setup records a personal paper position in Supabase.
- The app checks completed provider bars during authenticated watchlist scans while the app is active. New trades keep the full quantity at Target 1, then trail the stop one ATR behind the most favorable completed-bar price, with a breakeven floor and no stop loosening; the whole position exits at Target 3 or the trailing stop. Bar-only fills are assumptions; same-bar stop/target collisions resolve as stops, and a gap through stop uses a worse assumed open price.
- With automatic paper mode enabled in Settings, only candidates with sufficient historical examples and positive conservative net expectancy after estimated Groww charges can be journaled. Three consecutive net-loss automatic trades pause further automatic entries for the rest of the India-local day, with the reason shown on the dashboard. Otherwise entries are restricted to the weekday session and no position may already be open. The candidate with the highest estimated net P&L after charges is selected, and the dashboard explains whether the entry was recorded or why it was skipped. Automatic entries are idempotent per symbol/bar/strategy. The database rechecks opt-in, time window, risk, allocation, and the single-position rule.
- Manual close remains available in the journal.
- Closed paper trades show simulated P&L, win rate, and profit factor. Brokerage, taxes, slippage, order fills, liquidity, and market impact may not be fully represented.
- Closed journal P&L deducts estimated Groww NSE intraday charges for one entry and one exit order. The journal shows gross P&L, estimated charges, and net P&L separately; performance summaries and daily calendar use net P&L. These are estimates, not actual broker billing or fills. Position sizing includes estimated fees at the stop in the configured per-trade risk limit.
- No broker order is transmitted.

## Rule evaluation and WAIT diagnostics

The Model health page summarizes compact, per-user observations of BUY/SELL/WAIT for each symbol and completed five-minute bar. It displays resolved counts, raw outcome rate, expectancy in R, date range, strategy version, and pending count. WAIT outcomes show separate hypothetical long and short diagnostics. They are not real positions and never enter journal P&L.

The evaluation data is used to inspect the fixed rules; the app does **not** train an ML model or automatically change its indicators or strategy criteria from outcomes. It does use a conservative historical-rate confidence bound and daily automatic-entry loss circuit breakers to stop entries when the evidence does not support positive estimated net expectancy or recent automatic trades are losing. Automatic paper trading supplies more simulated trade observations for review. Evaluation updates and paper entries/exits occur only when an authenticated app scan runs and usable provider bars are available. If the page/app is closed, no unattended scan or exit monitor runs.

The Model health page shows per-stock BUY/SELL eligibility progress from the user's resolved directional observations. Target-first and stop-first outcomes supply the 30-example minimum and historical target/stop frequency for that same stock and direction; WAIT, timeout, pending, and unknown observations do not count toward that minimum. The **Strategy improvement review** uses these same per-user resolved directional observations to show exploratory indicator-bucket differences when the sample has at least 30 outcomes and each bucket has at least 15 observations. It separately flags symbol/direction journal groups with at least five closed trades and negative net P&L. Journal and signal-observation datasets are not joined as if they were the same trades. Results are in-sample hypotheses, not causal evidence; no indicator, signal, or setting is changed automatically. Changes should only be considered after validation on later unseen data with estimated costs against the unchanged baseline.

## Backtest

The Backtest page simulates a fixed EMA/VWAP strategy against the provider's available 15-minute history (roughly 60 days). It reports trade count, win rate, return, maximum drawdown, profit factor, expectancy, average outcomes, per-trade Sharpe, and an equity curve. Costs and bar-based fills are approximations; the simulation is not a prediction, walk-forward ML validation, or proof that the live scanner will perform similarly.

## Accounts and database

- Supabase Auth stores registered accounts. App data uses shared `paper_trades`, `user_settings`, and `signal_observations` tables with `user_id` and row-level security.
- A signed-in user can read/write only that user's journal, settings, and evaluation records.
- There is no app-provided admin directory or login-location collection.
- Apply migrations in order: `backend/migrations/001_personal_data.sql`, `backend/migrations/002_allocation_and_evaluation.sql`, `backend/migrations/003_automatic_paper_trading.sql`, `backend/migrations/004_paper_entry_window.sql`, `backend/migrations/005_single_open_position.sql`, `backend/migrations/006_trailing_paper_exits.sql`, `backend/migrations/007_unbounded_paper_settings.sql`, then `backend/migrations/008_groww_intraday_charges.sql`.
- Migration 007 removes the fixed upper limits for positive reference capital, risk percentage, and daily paper allocation. A risk percentage above 100 means the configured paper risk budget can exceed the reference capital; settings remain simulation-only and positive finite values are required.
- Migration 008 adds estimated Groww charge accounting and converts previously closed paper-trade P&L to net of estimated charges.
- Only a Supabase public anon/publishable key is used by the app. Never put a service-role/secret key in frontend or backend app configuration.

## Suggested way to use it

1. Sign in and confirm Supabase migrations are applied.
2. In **Settings**, choose reference paper capital, risk percent, and daily paper allocation. Optionally enable automatic paper mode; it starts off.
3. Review market data freshness and the reason/sample count for any setup. WAIT means do not paper-enter that setup.
4. Either accept enabled setups manually or enable automatic paper mode to let eligible setups enter the journal during active scans; review open/closed simulated positions in **Paper journal**.
5. Leave the signed-in app active during market hours if you want scans, observation resolution, and paper stop/target checks to keep advancing.
6. Compare **Model health** (all observed calls and separate WAIT diagnostics), **Paper journal** (your selected paper trades), and **Backtest** (historical simulation) as different evidence sets.

All outputs are educational decision-support information, not investment advice. Verify provider data and trading decisions independently.
