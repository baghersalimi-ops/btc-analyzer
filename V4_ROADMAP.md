# BTC Analyzer V4 — Implementation Roadmap

## Baseline and preservation rules

- Repository: `baghersalimi-ops/btc-analyzer`
- V3.14 reference branch: `v3.14-pullback-trade-plan`
- Research baseline: commit `6e6b1147fed66736c5b2e96876a60fc04ea578e1` (timing-safe V3.14 backtest)
- V4 development branch: `v4-market-scanner-foundation`
- V3.14 analyzer logic is frozen for this work. Do not edit `btc_analyzer.py`, the V3.14 route engines, or the V3.14 backtest logic as part of the initial V4 foundation.
- No live order placement. All V4 work is analysis-only / research-only until separately approved and validated.

## Verified V3.14 research baseline

The GitHub Actions run `40199478335` completed successfully on 2026-10-25:
- Window: 60 days
- Market: BTC_IRT on Bitpin
- Timeframes: 5m / 15m / 1h
- Valid trades: 20
- Route counts: Breakout 15, Retest 4, Pullback 1
- Realized result: +7.25R
- Mean: +0.36R per trade
- Positive trades: 60%
- Maximum drawdown: -4.00R

This is a research result, not a production-performance claim. Fees, slippage, out-of-sample validation, and further robustness checks remain required.

## V4 product direction

V4 is intended to add the following capabilities around the V3.14 engine, not replace it:

1. Market scanner and ranked watchlist.
2. Market overview and multi-timeframe report.
3. Independent Breakout / Retest / Pullback status per symbol.
4. Trade recommendation with explicit No Trade / Waiting / Valid states.
5. Entry zone, stop, staged targets, weighted R:R, expiry and invalidation.
6. Position sizing calculator (risk-first; leverage affects margin, not permitted risk).
7. Chart snapshot for each actionable setup.
8. Performance analytics and per-route/per-symbol validation.

## Data-source principles

- Bitpin remains the execution-market reference for BTC_IRT.
- Bitpin public market discovery and ticker endpoints may be used for discovering eligible markets.
- External venues (e.g. Binance / Bybit; OKX as an additional scanner source) must remain separately identified data sources; their volume, trades, order books and deltas must never be represented as Bitpin data.
- The initially approved analysis combination is Bitpin plus Binance / Bybit. OKX may supplement discovery but must not be silently substituted for either source.
- A signal derived from a spot market is not automatically an executable short. Directional research signals and venue-specific execution eligibility must be reported separately.
- Order Flow / footprint features are deferred until source-level trade-side and historical depth data are verified.

## Implementation sequence

### Phase 0 — Baseline preservation (current)
- Create an isolated V4 branch from the timing-safe V3.14 research commit.
- Record baseline metrics and constraints.
- Do not change V3.14 strategy behavior.

### Phase 1 — Market discovery and scanner contract

- Latest scanner build includes separate Binance USD-M perpetual discovery and canonical Bitpin symbol joins.
- CI regression test expects four independent sample rows across spot and perpetual groups, with three Binance rows split across two market types.
- Verify Bitpin markets/tickers response schemas and rate limits.
- Define eligible quote currencies, tradability filters, liquidity filters, and symbol-universe size.
- Build a read-only scanner with deterministic tests and explicit data-source labels.
- Add Binance USD-M perpetual discovery as a separate market type; never merge its volume or prices with spot.
- Normalize Bitpin symbol aliases (`BTC/IRT` and `BTC_IRT`) before ticker joins.
- Continue validating Bitpin ticker turnover fields; do not infer quote turnover from base volume unless its time window and units are verified.
- Do not rank symbols using unsupported or missing volume fields.

- Add OKX USDT perpetual swap discovery using public instrument/ticker data; convert documented base-volume to quote turnover transparently.
- Treat OKX `live` instrument state as tradable for scanner ranking.
- Restrict the OKX perpetual scanner to crypto `instCategory=1`, excluding tokenized equities and commodities.
- Bitpin ticker field semantics remain under verification; do not infer 24h percentage or turnover from `daily_change_price` until its units are confirmed.

### Phase 2 — V3.14 multi-symbol analysis adapter (in progress)
- Add `v4_multi_symbol_adapter.py`; keep `btc_analyzer.py` unchanged.
- Normalize and validate venue OHLCV data before passing it to V3.14.
- Require 1m / 5m / 15m / 1h candle sets, with at least 220 valid candles per timeframe.
- Reuse V3.14 timeframe analysis, market decision, Breakout / Retest / Pullback engines, and route arbitration through dependency injection.
- Preserve venue, market type, symbol, candle counts, and source timestamp in every analysis result.
- Keep position sizing and execution disabled in the adapter.
- Expose the existing V3.14 directional SHORT candidate separately; do not treat it as a route-approved short until a dedicated short route and short trade-plan tests exist.
- Extend CI to run both scanner and adapter regression tests.
- Add `v4_bitpin_data.py` for public Bitpin OHLCV retrieval using `/api/v1/mkt/candles/`, preserving the venue and market labels.
- Add `analyze_bitpin_symbol()` to connect the four Bitpin candle sets to the isolated V3.14 adapter.
- Add deterministic tests for Bitpin response envelopes, row normalization, sorting, deduplication, timeframe/limit validation, and source labels.
- Add a live, read-only BTC_IRT smoke test to GitHub Actions; it checks actual endpoint availability and runs the unchanged V3.14 analysis pipeline.
- Next: compare the adapter's BTC_IRT outputs against a direct V3.14 reference run on identical candle snapshots, then add Binance / Bybit candle clients.

### Phase 3 — Report generation
- Market overview, per-timeframe summary, per-route status, trade plan, expiry, invalidation, and chart snapshot.
- Report No Trade reasons, not just directional bias.

### Phase 4 — Position sizing and performance analytics
- Risk-first sizing with fees/slippage assumptions.
- Per-symbol and per-route expectancy, drawdown, trade counts, and out-of-sample evaluation.

### Phase 5 — Telegram delivery / paper observation
- Read-only reports and alerts first.
- No automatic execution in this phase.

## Acceptance criteria

- Existing V3.14 self-tests and timing-safety self-test continue to pass unchanged.
- Scanner tests cover malformed API payloads, inactive markets, missing tickers, and duplicate symbols.
- Every reported value includes its source venue and timestamp.
- Scanner ranking is explainable and reproducible.
- No live trading credentials are required for public market scanning.
