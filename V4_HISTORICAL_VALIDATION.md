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
- Report route-level counts, win rate, expectancy in R, profit factor, max drawdown, unresolved/open trades, and uncertainty/sample-size warnings.
- Use chronological in-sample/out-of-sample separation; do not tune on the evaluation period.
- Keep Short out of the accepted matrix until a real Short route is independently implemented and tested.
- Keep execution, wallet access and position sizing disabled.

## Acceptance boundary

Stage 1 only tests timestamp alignment. It does not backtest route profitability and must not be described as proof of a trading edge.
