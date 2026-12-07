# V4 Historical Route Validation — Stage 1

Branch: `v4-market-scanner-foundation`

## Objective

Validate the three V3.14 long routes (Breakout, Retest, Pullback) on historical BTC/IRT data without changing the V3.14 engine and without enabling execution.

## Audit findings in the existing V2 backtest

The current `backtest_v314.py` is useful as a reference, but its results are not yet accepted as unbiased evidence:

1. It iterates over 5m candle OPEN timestamps and includes the candle with timestamp `<= t` in the analysis. If Bitpin timestamps mark candle opens, the final OHLC values of that still-forming candle leak into the signal.
2. The higher-timeframe selection also uses `timestamp <= t`; it can include an unfinished 15m/1h candle.
3. The signal is evaluated against future 5m bars, but entry is not explicitly modeled at the next bar open. A plan's close-derived entry price is therefore not necessarily an executable fill.
4. The TP/SL resolver is not fully conservative after TP1: if TP2 and breakeven are both touched in one candle, it gives TP2 priority without knowing intrabar order.
5. The script has two definitions of `evaluate_signal`; the later definition silently overrides the earlier one.
6. Fee and slippage assumptions are not parameterized in the reported R results.
7. One global active-trade lock and route-priority selection mean the current output is not an independent performance study of all three routes.

These are audit findings, not proof that every historical result is wrong. They mean the reported historical performance needs a controlled re-test.

## Stage 1 implementation

`v4_historical_validation.py` provides pure time-alignment primitives:

- Candle timestamp convention is explicit (`open` or `close`); default is open time.
- A candle is available only after its full timeframe has elapsed.
- 5m decision instants are candle close times, not candle open times.
- Multi-timeframe alignment selects only fully closed 5m/15m/1h candles.
- The assumed market entry candle is the first 5m candle opening at/after the decision instant.

Timestamp convention: Bitpin's published API contract describes candle `ts` as the candle OPEN time in seconds (see [Bitpin API contract notes](https://github.com/Erfouni/bitpin-ai-connector/blob/main/docs/api-contract.md)). The harness therefore defaults to `timestamp_kind="open"`. Before a performance claim, the first downloaded raw payload will still be retained and checked for timestamp cadence and alignment against the API response.

## Stage 2 requirements (not yet implemented)

- Reuse the frozen V3.14 route functions; do not modify their thresholds.
- Generate Breakout, Retest and Pullback candidates independently, rather than allowing route priority to hide otherwise valid candidates.
- Evaluate entry at the next 5m candle open; retain planned levels and actual fill separately; reject gap-invalid entries.
- Resolve same-candle ambiguity conservatively (stop-first before TP1; after TP1, breakeven before TP2 if both are touched).
- Make fee and slippage explicit configurable inputs; never silently assume zero costs.
- Report route-level counts, win rate with a 95% Wilson interval, expectancy in R, profit factor, max drawdown, unresolved/open trades, and a low-sample warning below 30 resolved trades.
- Use chronological in-sample/out-of-sample separation; do not tune on the evaluation period.
- Keep Short out of the accepted matrix until a real Short route is independently implemented and tested.
- Keep execution, wallet access and position sizing disabled.

## Acceptance boundary

Stage 1 only tests timestamp alignment. It does not backtest route profitability and must not be described as proof of a trading edge.


## Stage 2 implementation (independent route evaluator)

Added:

- `v4_historical_route_engine.py`: independent Breakout/Retest/Pullback candidate generation, long-plan validation, next-open execution simulation, explicit fees/slippage, conservative intrabar resolution, route statistics and JSON report builder.
- `v4_historical_route_backtest.py`: BTC/IRT Bitpin history runner using closed 5m/15m/1h candles and the frozen V3.14 analysis functions.
- `test_v4_historical_route_engine.py`: deterministic simulation and independent-route tests.

Execution model:

- Signal is computed at the close of a 5m candle using only fully closed 5m/15m/1h candles.
- Entry is the next 5m candle open plus adverse entry slippage. If the fill is not strictly between SL and TP1, the candidate is rejected as `GAP_INVALID`.
- 50% is sold at TP1; the remaining 50% targets TP2 with breakeven protection.
- Before TP1, a candle touching both SL and TP1 is resolved stop-first.
- After TP1, a candle touching both breakeven and TP2 is resolved breakeven-first.
- Fees and slippage are explicit per-side basis-point inputs. Defaults are 10 bps fee and 5 bps slippage per side; these are research assumptions, not verified Bitpin fee-tier values.
- Each route has its own cooldown until its previous simulated trade resolves. Different routes may overlap; this intentionally creates independent route-level samples and must not be interpreted as a single portfolio equity curve.
- Shorts, leverage, wallet access, sizing and order execution remain disabled.

Run locally or in a manually dispatched research environment:

```bash
python v4_historical_route_backtest.py --days 60 --fee-bps 10 --slippage-bps 5
```

The runner writes a per-trade CSV and a route-level JSON report. Censored trades without a full evaluation horizon are excluded from realized-R metrics and counted as unresolved. The report includes a 95% Wilson interval for win rate and flags fewer than 30 resolved trades as a low sample. The default 288-bar horizon is 24 hours on 5m candles. A manual GitHub Actions workflow is available at `.github/workflows/v4-historical-route-validation.yml`; open Actions → V4 Historical Route Validation → Run workflow, choose the window and cost assumptions, and download the resulting artifact.

## Stage 2 limitations / acceptance boundary

- This runner is a research harness, not a claim of profitability. Its first live historical run still needs review of downloaded candle coverage, duplicates/gaps, API pagination, timestamp cadence, and fee assumptions.
- V3.14 plan levels are calculated at signal close, but actual entry is shifted to the next candle open; the stop/targets remain the engine's original absolute levels. A gap that invalidates the plan is rejected rather than silently repriced.
- Same-candle OHLC data cannot reveal exact intrabar path. Conservative stop-first / breakeven-first rules reduce optimism but do not recover true tick order.
- Route overlap is allowed between different routes; therefore route metrics are independent strategy diagnostics, not additive portfolio returns.
- The current implementation is long-only because the V3.14 route arbiter and validated trade plans are long-oriented.
- No parameter optimization is performed. Any future tuning must be isolated to an in-sample period and reported on a later chronological out-of-sample period.


## Audit hardening after first runner inspection

The research runner was tightened before accepting any performance result:

- A signal is entered only if a 5m candle exists at the exact next-candle timestamp. The runner no longer silently enters several candles late after a data gap.
- The realized fill must preserve at least 1R to TP1 after adverse entry slippage; otherwise the candidate is classified as `GAP_INVALID`.
- A missing 5m candle during an open simulated trade marks the trade `DATA_GAP` and unresolved; it is not assigned an optimistic outcome.
- Holding duration counts bars actually processed through the exit, not the full maximum horizon.
- The report includes per-timeframe candle counts, timestamp range, expected interval, gap counts and estimated missing-candle counts.
- Data-quality gaps and skipped next-candle entries must be reviewed before performance metrics are interpreted.

These controls were added after code review. The first historical run started before these corrections and must be treated as diagnostic only; the corrected run is the one eligible for review.


The route report also includes an independent BTC/IRT buy-and-hold benchmark over the same evaluation window (first evaluation candle close to last evaluation candle close), including return and maximum drawdown. This is a market-context benchmark in percentage terms; it is not directly interchangeable with per-trade R metrics. Route reports also separate entry-filled counts and outcome categories such as stop, TP1/BE, TP2, time exit, data gap and invalid next-open fill.


## Reproducible source snapshots

Each historical run now exports normalized 5m, 15m and 1h OHLCV CSV snapshots and records their SHA-256 hashes in the JSON report. The GitHub Actions artifact archives these source snapshots together with the trades CSV and report. This allows later cost-sensitivity and reporting changes to reuse the exact same historical data rather than silently fetching a different market-data sample.


## Independent audit of the legacy V3.14 backtest harness

Code review of `backtest_v314.py` found a material timing issue in its legacy `make_results_at(t, ...)` path: it selects 5m, 15m and 1h rows using candle OPEN timestamps `<= t`, while the loop treats `t` as the decision instant. For open-time candle timestamps, this can include a candle that has not yet closed at decision time (most directly the current 5m candle). That can introduce look-ahead bias in the legacy backtest output.

The V4 research runner intentionally does not reuse that signal-timing loop. It evaluates each 5m bar only at its close (`open_timestamp + 300s`) and includes a 5m/15m/1h candle only when its full duration has elapsed. Entry is then simulated at the next 5m candle open. This timing difference must be kept explicit when comparing any legacy V3.14 backtest result with V4 research results.

The legacy backtest also applies one global active-trade lock, whereas V4 route diagnostics use independent cooldowns per route and permit cross-route overlap. Therefore route-level V4 R statistics are not directly comparable to the legacy combined trade sequence or portfolio drawdown. A later combined-portfolio simulation must define one shared capital/equity path and a conflict/priority rule for simultaneous route signals.

The legacy file contains two definitions of `evaluate_signal`; the later definition overrides the earlier one at runtime. This is a maintainability hazard and should be cleaned up only in a separately reviewed change, not silently inside the V3.14 analyzer.


## Stage 3 — auditable Bitpin history ingestion

A V4-only data source, `v4_bitpin_history.py`, now fetches public OHLCV history independently of the legacy `backtest_v314.py` module. The V3.14 backtest source and analyzer logic remain unchanged.

The retrieval layer:
- Uses the documented maximum of 10,000 candles per request and non-overlapping inclusive time windows.
- Records every request window, including windows that return no rows.
- Counts raw rows, parsed rows, malformed rows, out-of-window rows, and duplicate timestamps before deduplication.
- Fails closed if a response exceeds the requested safety cap or cannot be interpreted.
- Does not use authentication, wallet endpoints, or order endpoints.

The historical runner now includes per-timeframe fetch diagnostics alongside normalized-data diagnostics:
- API request count and empty-window count;
- raw duplicate and invalid-row counts;
- out-of-window row count;
- non-grid timestamps and irregular intervals;
- gap count and estimated missing candles;
- normalized Snapshot CSVs, SHA-256 hashes, and the same-window BTC/IRT buy-and-hold benchmark.

The estimate of missing candles is now limited to gaps whose timestamp delta is an exact multiple of the timeframe. Irregular intervals are reported separately instead of being silently folded into that estimate.

A new deterministic test module, `test_v4_bitpin_history.py`, covers window boundaries, empty responses, raw duplicates, malformed rows, out-of-window rows, and fail-closed behavior when the response exceeds the configured maximum.

### Important limitation

The earlier historical artifacts did not preserve raw API responses or per-request diagnostics. Therefore their reported 5m gaps cannot be attributed retrospectively to Bitpin itself, the API query windows, or the old ingestion/normalization process. A fresh run on this branch is required to distinguish these causes. No strategy-performance conclusion is accepted until that fresh artifact is reviewed.


## Stage 4 — independent Binance Spot BTCUSDT market data

The V4 historical runner now supports two explicitly separate market-data sources:
- `BINANCE_SPOT` (default): public Binance Spot klines; default symbol `BTCUSDT`.
- `BITPIN`: public Bitpin candles; default symbol `BTC_IRT`.

The scheduled/triggered validation workflow now evaluates `BTCUSDT` from Binance Spot by default. It runs the same frozen V3.14 indicator and route-plan functions over the Binance OHLCV history, but does not call Bitpin candle or wallet endpoints. No API key, account connection, wallet access, leverage, or order execution is used.

The Binance adapter (`v4_binance_history.py`) uses the public Spot klines endpoint, millisecond open/close timestamps, UTC interval alignment, paginated requests capped at 1,000 candles, retry handling, and an auditable per-page record. It records raw duplicate timestamps before out-of-window filtering, malformed rows, out-of-window rows, empty responses, request counts, and unique normalized candles. The adapter rejects incomplete terminal candles and fails closed on invalid responses.

The deterministic Binance adapter tests are included in the historical validation workflow. A separate CI run passed all five adapter tests before the first full BTCUSDT historical evaluation was launched.

### Interpretation boundary

- Binance Spot BTCUSDT is the current independent reference series for V4 research because the user's crypto-denominated holdings and intended quote currency are USDT.
- Spot OHLCV is not Futures OHLCV. If leveraged Futures execution becomes the target, USDⓈ-M Futures history must be collected and evaluated separately; do not merge it with Spot candles.
- A Binance Spot backtest does not establish executable profitability on another venue. Venue-specific spread, fees, slippage, liquidity, and execution-price differences require a later independent execution-venue validation.
- The V3.14 analysis functions are reused as signal logic, but the old Bitpin-specific fetch path is bypassed. The research runner remains read-only.
- No performance conclusion is accepted until the BTCUSDT artifact, coverage diagnostics, snapshot hashes, route report, and trade-level CSV have been reviewed.
