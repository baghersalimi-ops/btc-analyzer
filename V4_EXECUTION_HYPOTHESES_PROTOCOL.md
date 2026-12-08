# V4 Execution Hypotheses — Research Protocol

**Branch:** `v4-market-scanner-foundation`  
**Status:** protocol proposal; no strategy or execution code changed  
**Reference market:** Binance Spot BTCUSDT  
**Source candidate set:** V4 historical route runner CSV and matching 5m OHLCV snapshot

## Objective

Compare three pre-declared ways to enter the same V3.14 long-route candidates. Signal generation, planned stop, TP1, TP2, route cooldowns, candle-close timing, and conservative exit ordering remain frozen. This is a read-only historical research exercise; it does not place orders or access an exchange account.

The comparison must include every candidate, including rejected and unfilled candidates. A no-fill is not a losing trade and must never be silently dropped from the execution funnel.

## Shared controls

- Use the exact same candidate list and SHA-256-verified 5m snapshot for all hypotheses.
- Preserve the original planned entry, stop, TP1 and TP2. Do not optimize or re-price the strategy levels.
- Keep the existing long-only scope; Short, leverage, sizing, portfolio capital allocation and live execution remain disabled.
- Use fee = 10 bps per side as the initial research assumption. This is not a verified user-specific exchange fee tier.
- Model adverse exit slippage = 5 bps per side in all three hypotheses. Entry slippage is model-specific and must be reported separately.
- Preserve the existing conservative exit policy: stop-first before TP1; breakeven-first after TP1; 50% TP1 and 50% TP2/BE; 288-bar maximum holding horizon.
- Reject any filled entry whose actual gross TP1/stop R:R is below 1.00. Also report net cost-adjusted TP1/stop R:R as a diagnostic; do not silently substitute it for the original gross gate.
- A missing candle, duplicate timestamp, or insufficient future horizon must fail closed or be marked unresolved. No late entry after a data gap.
- OHLC bars do not reveal intrabar order. If entry and an exit level are both touched in the entry bar, classify the fill as ambiguous and do not award an optimistic outcome.

## Hypothesis A — Market at next 5m open (baseline)

- Entry opportunity: the first 5m candle opening exactly at the signal decision timestamp.
- Fill: next-bar open plus 5 bps adverse entry slippage.
- If the 1R gate or stop/target validity fails, classify as rejected.
- This is the current V4 baseline and must reproduce the existing historical results before any cross-model comparison is accepted.

## Hypothesis B — Resting limit at planned entry

- Place a buy limit at the original planned entry, beginning with the first 5m candle after the signal.
- Keep it active for at most 3 complete 5m candles (15 minutes); cancel it after that window.
- To reduce optimistic touch-fills, require the candle low to trade at least 1 bp below the limit. A mere exact touch is not a fill.
- Assume fill at the limit price, never a better price. A limit order cannot receive a worse entry price than its limit; therefore do not add adverse entry slippage to the limit fill.
- If the candle opens below the limit, still conservatively record the fill at the limit rather than assuming price improvement.
- If the fill candle also touches the stop or TP1, classify it as AMBIGUOUS_FILL_BAR and exclude it from realized outcome statistics.
- If no qualifying penetration occurs within 3 bars, classify as LIMIT_NOT_FILLED. Do not extend or chase the order.
- This candle-based fill proxy cannot model queue priority, displayed depth, partial fills or cancellations. Results are an optimistic-to-neutral proxy, not a guarantee of executable fills; the 1 bp penetration requirement is a conservative filter, not a queue model.

## Hypothesis C — One-bar close reconfirmation

- Do not enter at the immediate next open. Wait for the first full 5m candle after the signal to close.
- Reconfirm only if that candle is bullish (close > open), its close is at or above the original planned entry, and its close is no more than 5 bps above the planned entry.
- If reconfirmation passes, enter at the following 5m open plus 1 bp adverse entry slippage.
- Apply the same gross 1R gate at the actual fill. If the following open is missing, outside the permitted 5 bps deviation, or causes TP1 R:R below 1R, skip the candidate; do not chase a later candle.
- If the reconfirmation candle itself touches the stop or TP1, classify it as CONFIRMATION_BAR_AMBIGUOUS and skip it. The signal cannot be assumed to have been confirmed before an intrabar exit.
- This is a deliberately narrow, pre-declared confirmation rule. It is not to be tuned on the evaluation window.

## Required outputs

For each route and each hypothesis, report:
- candidate count, eligible count, entered count, rejected count, no-fill count, ambiguous count and unresolved count;
- entry delay in bars and fill price relative to planned entry;
- gross and net TP1/stop R:R distributions;
- resolved trade count, wins/losses, win rate with 95% Wilson interval, expectancy R, net R, profit factor and max drawdown R;
- exit outcome counts, fee R, entry-slippage R and exit-slippage R separately;
- candidate funnel and reasons for every rejection/no-fill;
- a same-window BTC buy-and-hold benchmark and data-quality/hash checks.

The report must distinguish (a) candidate acceptance, (b) actual simulated fills, and (c) realized trade outcomes. A candidate passing the entry gate is not proof of edge.

## Validation sequence

1. Reproduce the baseline market model against the existing run artifact.
2. Test the limit and reconfirmation fill-state machines with deterministic unit tests, including gap opens, exact touches, penetration, ambiguous fill bars, no-fill expiry, missing candles and 1R rejection.
3. Run all three models against the identical historical candidate set and snapshot.
4. Review per-candidate differences and all artifacts before drawing any conclusion.
5. Keep the models diagnostic until a later chronological out-of-sample window confirms robustness.

## Interpretation boundary

This protocol does not authorize changes to V3.14 signal generation, TP1/TP2 geometry, the 1R threshold, or live execution. A higher fill count is not inherently better; only independently validated net outcomes and out-of-sample stability can support a later decision.


## Critical correction to the preliminary comparison

The first comparison used the 41-row candidate CSV from the Market baseline. That CSV already reflects the Market model's route cooldown decisions. It is suitable for a preliminary execution-mechanics diagnostic, but it is **not** a fair final comparison of three execution models because Limit and Conditional may have different active-order and cooldown states.

The final runner must therefore:

1. Generate one chronological stream of all valid V3.14 route plans from fully closed 5m/15m/1h candles, without applying any execution-model cooldown.
2. Feed that identical raw signal stream to each execution model.
3. Maintain a separate per-route cooldown and pending-order state for each model.
4. For Market, preserve the original baseline cooldown semantics so the regenerated Market results can be reconciled candidate-by-candidate with the historical V4 trade CSV.
5. For Limit, suppress same-route signals while its three-candle order is pending; after a no-fill expiry, allow the next eligible signal. A fill starts cooldown through its simulated exit.
6. For Conditional, consume only the confirmation opportunity when confirmation fails; a successful fill starts cooldown through its simulated exit.
7. Report suppressed-by-cooldown candidates separately from rejected, no-fill, filled, ambiguous and unresolved candidates.

The earlier 41-candidate comparison and its numerical results remain preliminary only. They must not be used to select an execution model. Final comparison acceptance requires complete raw-signal regeneration and successful Market baseline reconciliation.
