# V4 Execution-Cost / TP1 Diagnostic — 180-Day Binance Spot BTCUSDT

**Source backtest:** GitHub Actions run 47931213901  
**Source commit:** 8b817b77b90a5ebfa7acc413475fb8a6ede17456  
**Window:** 180 days, 2026-06-10 to 2026-12-07  
**Input population:** 41 CSV candidates (33 Breakout, 7 Retest, 1 Pullback); 38 historically rejected and 3 historically entered.

## Purpose and boundaries

This is an independent diagnostic. It does not change V3.14 signal generation, TP1/TP2 construction, stop placement, entry rules, or the historical backtest engine.

It matches each candidate's entry timestamp to the actual next-5m candle open in the Binance Spot snapshot. It then tests adverse entry and exit slippage of 0, 1, 2, 3, and 5 bps per side. Fee assumption is 10 bps per side.

Gross fill R/R is measured after entry slippage but before fees and exit slippage:

`gross_RR=(TP1-fill)/(fill-stop)`

Net cost-adjusted R/R applies adverse exit slippage and round-trip fees to both the TP1 and stop outcomes. It is an economic payoff ratio, not a simulated trade return. It does not model queue position, spread dynamics, market impact, partial-exit path dependence, or venue-specific execution effects.

## Reconciliation

At 5 bps entry slippage, the modeled entry fill matched the historical CSV entry_fill for **41/41 candidates**. Every entry timestamp matched exactly one 5m snapshot candle.

## Gross entry eligibility — historically rejected candidates only

The following table excludes the three candidates that actually entered in the original backtest. It directly compares the 38 rejected rows under alternative slippage assumptions.

| Slippage (bps/side) | Route | Rejected candidates | Gross R/R >= 1 |
|---:|---|---:|---:|
| 0 | Breakout | 33 | 26 |
| 0 | Retest | 4 | 4 |
| 0 | Pullback | 1 | 1 |
| 1 | Breakout | 33 | 0 |
| 1 | Retest | 4 | 3 |
| 1 | Pullback | 1 | 1 |
| 2 | Breakout | 33 | 0 |
| 2 | Retest | 4 | 3 |
| 2 | Pullback | 1 | 0 |
| 3 | Breakout | 33 | 0 |
| 3 | Retest | 4 | 2 |
| 3 | Pullback | 1 | 0 |
| 5 | Breakout | 33 | 0 |
| 5 | Retest | 4 | 0 |
| 5 | Pullback | 1 | 0 |

This confirms the structural interaction: the 33 Breakout candidates are constructed at approximately 1R TP1 before execution costs. Any positive adverse entry slippage moves their gross fill R/R below 1R. At zero slippage, 26 of 33 still pass using the actual candle open; the remaining seven are marginally below 1R due to the small difference between planned signal price and the next candle open.

## Cost-adjusted TP1-vs-stop ratio — all candidates

| Slippage (bps/side) | Route | Candidates | Gross R/R >= 1 | Net R/R >= 1 | Mean net R/R |
|---:|---|---:|---:|---:|---:|
| 0 | Breakout | 33 | 26 | 0 | 0.1288 |
| 0 | Retest | 7 | 7 | 0 | 0.3631 |
| 0 | Pullback | 1 | 1 | 0 | -0.0561 |
| 1 | Breakout | 33 | 0 | 0 | 0.0829 |
| 1 | Retest | 7 | 6 | 0 | 0.3122 |
| 1 | Pullback | 1 | 1 | 0 | -0.1066 |
| 2 | Breakout | 33 | 0 | 0 | 0.0407 |
| 2 | Retest | 7 | 6 | 0 | 0.2653 |
| 2 | Pullback | 1 | 0 | 0 | -0.1520 |
| 3 | Breakout | 33 | 0 | 0 | 0.0018 |
| 3 | Retest | 7 | 5 | 0 | 0.2220 |
| 3 | Pullback | 1 | 0 | 0 | -0.1929 |
| 5 | Breakout | 33 | 0 | 0 | -0.0678 |
| 5 | Retest | 7 | 3 | 0 | 0.1445 |
| 5 | Pullback | 1 | 0 | 0 | -0.2641 |

Under the stated 10 bps-per-side fee assumption, none of the 41 candidates reaches a net TP1-vs-stop ratio of 1. This is a deliberately strict economic screen, not a claim that none could produce a profitable realized trade. The TP1-vs-stop ratio is not the same metric as the backtest's realized net R.

## Conclusions

1. The Breakout rejection pattern is not explained by a large market gap. The historical entry fills reconcile exactly with the snapshot open plus the modeled 5 bps slippage.
2. Breakout TP1 geometry is the central structural issue: a planned 1R TP1 leaves no room for any positive adverse entry slippage under a strict gross 1R entry gate.
3. Fees and exit slippage further reduce the economic TP1-vs-stop ratio. The cost-adjusted screen is much stricter than the existing historical entry gate.
4. This diagnostic cannot infer outcomes for the 38 rejected candidates. They have no realized trade paths in the source backtest.
5. Do not lower the 1R threshold or alter V3.14 TP1 logic based on this report alone. The next research step is to compare explicit, pre-defined execution hypotheses and then run full forward-path backtests for any candidates admitted by those hypotheses.

## Reproduction

The reusable utility is `v4_execution_cost_diagnostic.py`. The V4 historical validation workflow now runs its unit tests, generates the report, and attaches Markdown, summary CSV, and candidate-level detail CSV to each validation artifact.

Example:

`python v4_execution_cost_diagnostic.py --trades v4_historical_trades.csv --snapshot v4_historical_snapshot/BTCUSDT_5m.csv --output-prefix v4_execution_cost_diagnostic --fee-bps-per-side 10 --slippage-bps 0,1,2,3,5`

No strategy logic or live execution behavior is changed.
