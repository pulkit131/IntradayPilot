# Implementation decisions

This is a record of meaningful product and engineering choices made while building the paper-trading features and investigating the Settings error. It records the reason for each choice, not every edit.

## 2026-10-05 — Paper-trading evaluation

| Decision | Reason |
| --- | --- |
| Record one compact observation per signed-in user, symbol, completed five-minute bar, and strategy version. | A unique key makes scans repeatable without storing duplicate snapshots on every refresh. Keeping indicator context small avoids turning the app into a market-bar archive. |
| Record BUY, SELL, and WAIT observations. | Evaluating only accepted trades would hide signals the rules declined to take. WAIT gets hypothetical long/short results so those diagnostics do not masquerade as user trades. |
| Keep signal evaluation separate from the private paper journal. | A rule outcome and a user-selected paper trade answer different questions; mixing them would distort personal P&L. |
| Resolve with subsequent same-session provider bars and a fixed 12-bar horizon. | This gives observations a consistent, bounded evaluation window using data the app already fetches. |
| Count a bar that crosses both stop and target as a stop; leave missing/gapped data unknown. | OHLC bars cannot establish intrabar ordering, and missing data cannot support a trustworthy result. Conservative/unknown outcomes avoid inventing a favorable result. |
| Use authenticated per-user observations with Supabase RLS rather than public writes or a privileged backend key. | The deployed app only has the public Supabase key. User-scoped writes preserve the existing security model without introducing service-role credentials or unauthenticated mutation endpoints. |
| Scan and resolve while the authenticated app is active; do not claim unattended processing. | No scheduler/cron service was configured. A public endpoint or unaudited privileged worker would be an unsafe shortcut; the UI documents that scans pause when the app is inactive. |
| Report sample counts, raw win frequency, expectancy in R, date span, and strategy version; do not auto-adjust the rules. | These values provide inspectable evaluation evidence. They are not a trained model or a promise of predictive accuracy. |

## 2026-10-05 — Daily allocation and paper exits

| Decision | Reason |
| --- | --- |
| Add a per-user daily paper allocation separate from reference capital and risk percentage. | Capital determines the per-trade rupee-risk budget, risk percentage limits loss at the stop, and allocation limits open-position notional. Separate inputs explain their different roles. |
| Treat allocation as India-local-day capacity, while open positions reserve notional across day rollover. | The label reflects the intended trading day; continuing positions still consume capacity and must not be counted as free merely because midnight passed. |
| Enforce risk and allocation both in the API and a database trigger. | UI-only checks can be bypassed, and API-only checks can race between simultaneous submissions. The database guard serializes against the user's settings row. |
| Check paper stops and targets only from completed provider bars during authenticated scans. | It provides useful paper-journal automation without representing the app as a broker or a live order monitor. It remains inactive when the app is not scanning. |
| Resolve stop/target collisions to stop and use the worse bar open for a gap through a stop. | OHLC data cannot show exact execution. Conservative assumed fills avoid overstating simulated performance. |
| Do not collect login location or build an admin directory as part of these features. | Neither is required for signal evaluation or the paper journal; collecting extra personal data would expand scope and privacy impact. |

## 2026-10-05 — Settings error diagnostics

| Decision | Reason |
| --- | --- |
| Include Supabase's HTTP status, error code, database message, and optional hint in backend errors, while logging only method/resource/status/code. | The previous generic 502 concealed actionable causes such as a missing migration. The diagnostic text identifies configuration/schema issues without logging request payloads, bearer tokens, or credentials. |
| Format non-string API error details in the frontend instead of coercing objects with JavaScript's default string conversion. | FastAPI validation errors can be structured objects/arrays; coercing them directly yields the unhelpful `[object Object]`. |
| Keep a generic HTTP-status fallback when a response has no readable error detail. | It remains useful for empty, non-JSON, or malformed error responses without masking the original HTTP failure. |

## 2026-10-05 — Documentation

| Decision | Reason |
| --- | --- |
| Add separate `flow.md`, `knowledge.md`, and this `decisions.md`. | The user asked for distinct execution flow, capability guidance, and an ongoing rationale log; keeping each focused makes the project easier to understand and maintain. |
| Document existing limitations alongside features. | The Yahoo Finance data source, active-app scan requirement, approximate paper fills, and lack of model learning materially affect how results should be interpreted. |

## 2026-10-06 — Opt-in automatic paper trading

| Decision | Reason |
| --- | --- |
| Keep automatic entries off by default and expose an explicit per-user Settings opt-in. | Paper positions should never appear without the account holder knowingly choosing automation. |
| Permit technically valid, adequately fresh BUY/SELL candidates below 30 historical examples when the user opts in, while leaving frequency/probability null. | Historical decision, superseded on 2026-10-18: candidate outcomes are now collected in disabled shadow mode, and all entries require the per-account sample and fee-aware eligibility gates. |
| Keep market-hours, completed/fresh-data, position-sizing, per-trade risk, and daily-allocation guards for automatic entries. | Automation should not bypass the same safety checks as manual paper positions. |
| Initially limit automatic positions to one open paper position per stock, enforce with a settings-row lock and database trigger, and deduplicate by user/stock/signal-bar/strategy. | Client checks alone can race across simultaneous refreshes; database enforcement provides a final guard and stable idempotency. Existing manual positions in that stock also prevent an automatic overlap. |
| Use the existing authenticated 60-second watchlist scan and bar-based exit monitor; do not add a public endpoint, service-role key, cron, or broker integration. | This reuses current user-scoped data access and explicitly limits operation to when the signed-in app is active. |
| Label automatic rows in the private journal and retain rule version/bar provenance. | Users can distinguish simulated auto entries from manually accepted ones and inspect their origin. Outcomes are review data, not self-training; fixed rules are not altered. |

## 2026-10-06 — Restrict new entries to the usable chart window

| Decision | Reason |
| --- | --- |
| Allow new paper entries only on weekdays from 09:30 inclusive to 15:15 exclusive, using Asia/Kolkata time. | The user requested entries within the period their charts/data are available, avoiding the opening and closing edges. |
| Apply the window to generated signal eligibility, manual API submissions, and the database insert trigger. | Multiple layers prevent manual or direct authenticated database writes from bypassing the intended entry hours. |
| Keep paper exit monitoring and outcome resolution independent of the entry window. | Existing open positions still need stop/target checks and historical observations need resolution after new-entry time has ended. |

## 2026-10-06 — Use one account-wide paper position

| Decision | Reason |
| --- | --- |
| Permit only one open paper position per user account, for both manual and automatic entries. | Multiple small leftover allocations were producing tiny positions; concentrating on one open setup avoids accumulating scattered positions. |
| After scanning all symbols, automatic mode selects the eligible candidate with the highest opportunity score and sizes it within existing risk and allocation limits. | Selection should compare the whole watchlist rather than favor whichever symbol happens to be scanned first. Risk limits remain binding even when unused allocation is larger. |
| Enforce the single-position rule in API checks and a new migration trigger, serialized by the user's settings row. | API checks improve user feedback, while the database remains the final guard against concurrent submissions. |

## 2026-10-05 — Explaining backtest and evaluation metrics

| Decision | Reason |
| --- | --- |
| Add observation totals and break resolved outcomes into target-first, stop-first, timeout, and unknown counts. | A single rate hides its denominator and whether observations expired; the breakdown makes data quality and interpretation visible. |
| Show both target-first share across all resolved outcomes and target rate excluding timeouts. | These answer different questions. Naming both avoids presenting timeouts as stop hits or silently dropping them. |
| Explain R, pending/unknown outcomes, strategy version, and the same-session horizon in Model health. | Users need plain-language definitions and collection context before interpreting small per-account samples. |
| Describe backtests as historical what-if simulations and explain fixed entry/stop/target mechanics and metric meanings in the UI. | It clarifies the role of a backtest without implying it predicts live performance or trains the current rules. |

## 2026-10-05 — Dark mode

| Decision | Reason |
| --- | --- |
| Put an accessible sun/moon toggle in the top bar and remember the preference in local storage. | The control is easy to find, exposes its state to assistive technology, and persists across reloads without adding account-specific settings or database schema. |
| Scope dark-theme styles to the app shell's `data-theme` attribute instead of replacing the existing light theme. | The current light appearance remains unchanged by default; narrowly scoped overrides reduce risk to existing styling. |
| Pass the theme state into the chart and update chart colors when it changes. | The canvas-based chart does not inherit CSS colors, so it must be explicitly redrawn to avoid a bright chart panel inside the dark UI. |

## 2026-10-18 — Per-account setup evidence and eligibility

| Decision | Reason |
| --- | --- |
| Use resolved, same-user/symbol/direction observation outcomes for the 30-example eligibility gate instead of provider-history pattern counts. | This directly connects shadow observations to paper eligibility and makes progress visible by stock and side. |
| Count only the first resolved target/stop outcome in each contiguous same-direction five-minute signal episode. | Consecutive observations in one sustained signal are correlated and should not be presented as independent examples. WAIT, pending, timeout, and unknown outcomes do not count. |
| Preserve technically valid but ineligible directional candidates as disabled BUY/SELL shadow observations. | The system must record their eventual outcomes to learn a history without placing a trade while evidence is insufficient. |
| Show BUY/SELL sample progress per stock on Model health; keep the cost-aware confidence-bound gate and daily paper loss circuit breaker. | Users need to see what the threshold means and whether each side has enough evidence. Reaching 30 remains necessary, not proof of profitability. |
