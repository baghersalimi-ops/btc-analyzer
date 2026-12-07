# V4 Bitpin Parity Gate — Acceptance Record

Date: 2026-12-07  
Branch: `v4-market-scanner-foundation`

## Latest verified run

- GitHub Actions run: [#48](https://github.com/baghersalimi-ops/btc-analyzer/actions/runs/47838548192)
- Run ID: `47838548192`
- Commit: `cff72d060b05c200fce29264a8e59daa1d2bdded`
- Artifact: `v4-market-scanner-48`
- Artifact ID: `16066759998`
- Result: **PASS**

## Test design

The parity harness fetches Bitpin public OHLCV data once for each required timeframe, using one shared request-end timestamp. It then reuses that exact in-memory snapshot for:

1. Direct execution of the core functions in `btc_analyzer.py`.
2. Execution through `v4_multi_symbol_adapter.py`.

No second market-data fetch is used for the comparison. The raw source snapshot and machine-readable report are uploaded as workflow artifacts.

## Verified scope

Symbol: `BTC_IRT`  
Venue: `BITPIN`  
Market: `SPOT`  
Source: Bitpin public `/api/v1/mkt/candles/`  
Candles: 501 each for `1m`, `5m`, `15m`, and `1h`.

The comparison covers:

- Full per-timeframe analysis dictionaries.
- EMA20/50/200, RSI, MACD, MACD signal, ATR, and 20-period average volume arrays.
- Market decision and directional setup.
- Entry state and pullback entry.
- Independent Retest and Pullback trade plans.
- Route arbitration, selected trade plan, and final route decision.

Numeric comparison tolerance: `rtol=1e-12`, `atol=1e-12`.

Result in run #48:
- Analysis-field differences: **0**
- Indicator-array differences: **0**
- Direct final action: `WAIT`
- Adapter final action: `WAIT`
- Execution enabled: `false`
- Position sizing performed: `false`

## Acceptance boundary

This establishes parity for the exact source snapshot and engine/adapter revisions recorded in run #48. It does **not** prove parity for every possible market state, all route-triggering scenarios, other symbols, or other venues. Route-specific plans are now exposed by the adapter so future snapshots can compare them even when the final route is WAIT.

## Version-label note

The current `btc_analyzer.py` console banner still prints `V3.13`, while the repository's `backtest_v314.py` imports this module as its V3.14 engine. The parity test deliberately compares the direct and adapter paths against the exact `btc_analyzer.py` file on this branch (SHA-256 recorded in the report); the banner/version naming should be reconciled separately before changing or renaming the engine.

## Reproduction

The workflow runs:

```bash
python -m unittest -v test_market_scanner_v4.py test_v4_multi_symbol_adapter.py test_v4_bitpin_data.py
python v4_bitpin_parity.py --symbol BTC_IRT --limit 500 \
  --report bitpin_parity_report.json \
  --snapshot bitpin_candle_snapshot.json
```

A non-zero parity difference causes the workflow to fail before the market scanner proceeds.


## Synthetic route parity matrix

- Test file: `test_v4_route_parity.py`
- CI run: [#51](https://github.com/baghersalimi-ops/btc-analyzer/actions/runs/47839496323)
- Run ID: `47839496323`
- Commit: `f229c0f93b0e063a291f0ad2cbe3ad6ccfdd33e5`
- Result: **PASS**

The deterministic route matrix feeds controlled timeframe-analysis fixtures into the adapter and compares the adapter's route-related outputs against direct calls to the core V3.14 route functions. The market-data and indicator-generation stages are deliberately isolated in this matrix; it tests route orchestration, not whether synthetic candles naturally generate those indicator states.

Cases covered:

1. Breakout: entry-state readiness, MTF confirmation, selected plan, and final action.
2. Retest: confirmed retest plus momentum, independent Retest plan, and final action.
3. Pullback: confirmed higher-timeframe structure, momentum/EMA/RSI/quality checks, independent Pullback plan, and final action.
4. WAIT: no actionable route and no selected plan.
5. Priority collision: when Breakout and Retest conditions coexist, Retest wins as specified by the engine's priority rule.

The tests compare the complete route-related output dictionaries from both paths and assert execution and position sizing remain disabled. The CI deterministic-test step, live Bitpin parity gate, read-only scanner, and artifact upload all completed successfully in run #51.

## Remaining limits

The route matrix proves deterministic route-layer parity for the controlled fixtures. It does not prove that live market candles will generate every route scenario, nor does it test Short as an executable route. V3.14's route arbiter remains long-oriented. Next validation should include historical/live snapshots that naturally exhibit each route, followed by a separate version identity audit for the V3.13 banner versus the V3.14 engine label.
