#!/usr/bin/env python3
"""Independent TP1 / execution-cost sensitivity audit. Does not alter strategy logic."""
import argparse, csv, json, math
from collections import defaultdict
from pathlib import Path

def read_csv(path):
    with Path(path).open(newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))

def write_csv(path, rows):
    """Write heterogeneous diagnostic rows using the union of their keys."""
    if not rows:
        raise ValueError("cannot write CSV without rows")
    fieldnames = list(dict.fromkeys(key for row in rows for key in row))
    with Path(path).open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="raise")
        w.writeheader()
        w.writerows(rows)

def evaluate(row, candle_open, slip_bps, fee_bps):
    slip, fee = slip_bps / 10000.0, fee_bps / 10000.0
    planned, stop, tp1 = (float(row[k]) for k in ("planned_entry", "planned_stop", "planned_tp1"))
    fill = candle_open * (1 + slip)
    stop_exec, tp_exec = stop * (1 - slip), tp1 * (1 - slip)
    risk = fill - stop
    gross_rr = (tp1 - fill) / risk if risk > 0 else None
    net_reward = tp_exec * (1 - fee) - fill * (1 + fee)
    net_risk = fill * (1 + fee) - stop_exec * (1 - fee)
    net_rr = net_reward / net_risk if net_risk > 0 else None
    required_tp1 = (fill * (1 + fee) + net_risk) / ((1 - slip) * (1 - fee))
    planned_risk = planned - stop
    return {
        "open_price": candle_open, "scenario_entry_fill": fill,
        "slippage_bps_each_side": slip_bps, "fee_bps_per_side": fee_bps,
        "planned_rr_tp1": (tp1 - planned) / planned_risk if planned_risk > 0 else None,
        "gross_fill_rr_tp1": gross_rr, "net_cost_adjusted_rr_tp1": net_rr,
        "passes_gross_1r": gross_rr is not None and gross_rr >= 1.0,
        "passes_net_1r": net_rr is not None and net_rr >= 1.0,
        "required_tp1_price_for_net_1r": required_tp1,
        "required_tp1_in_planned_r": (required_tp1 - planned) / planned_risk if planned_risk > 0 else None,
    }

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--trades", required=True, type=Path)
    p.add_argument("--snapshot", required=True, type=Path)
    p.add_argument("--output-prefix", default="v4_execution_cost_diagnostic")
    p.add_argument("--slippage-bps", default="0,1,2,3,5")
    p.add_argument("--fee-bps-per-side", type=float, default=10.0)
    a = p.parse_args()
    slips = sorted({int(x) for x in a.slippage_bps.split(",") if x.strip()})
    if not slips or min(slips) < 0 or a.fee_bps_per_side < 0:
        p.error("slippage and fee assumptions must be non-negative")
    trades, candles = read_csv(a.trades), read_csv(a.snapshot)
    opens = {}
    for c in candles:
        ts = int(float(c["timestamp"]))
        if ts in opens:
            raise ValueError(f"duplicate snapshot timestamp: {ts}")
        opens[ts] = float(c["open"])
    out = []
    for t in trades:
        ts = int(float(t["entry_timestamp"]))
        if ts not in opens:
            raise ValueError(f"entry timestamp {ts} missing from 5m snapshot")
        for slip in slips:
            m = evaluate(t, opens[ts], slip, a.fee_bps_per_side)
            if slip == 5 and t.get("entry_fill"):
                m["matches_recorded_5bps_fill"] = math.isclose(m["scenario_entry_fill"], float(t["entry_fill"]), rel_tol=1e-9, abs_tol=1e-7)
            out.append({"route": t.get("route", "UNKNOWN"), "entry_timestamp": ts,
                        "historical_outcome": t.get("outcome", ""), **m})
    groups = defaultdict(list)
    for x in out:
        groups[(x["slippage_bps_each_side"], x["route"])].append(x)
    summary = []
    for (slip, route), xs in sorted(groups.items()):
        summary.append({"slippage_bps_each_side": slip, "route": route, "candidates": len(xs),
                        "gross_1r_pass": sum(x["passes_gross_1r"] for x in xs),
                        "net_1r_pass": sum(x["passes_net_1r"] for x in xs),
                        "mean_gross_rr": sum(x["gross_fill_rr_tp1"] for x in xs if x["gross_fill_rr_tp1"] is not None) / len(xs),
                        "mean_net_rr": sum(x["net_cost_adjusted_rr_tp1"] for x in xs if x["net_cost_adjusted_rr_tp1"] is not None) / len(xs)})
    prefix = Path(a.output_prefix)
    write_csv(prefix.with_name(prefix.name + "_details.csv"), out)
    write_csv(prefix.with_name(prefix.name + "_summary.csv"), summary)
    rejected = [x for x in out if x["historical_outcome"].startswith("ENTRY_REJECTED")]
    rej = defaultdict(list)
    for x in rejected: rej[(x["slippage_bps_each_side"], x["route"])].append(x)
    lines = ["# V4 Execution-Cost / TP1 Diagnostic", "",
      "Independent audit only. No signal, TP1, stop, V3.14 logic, or backtest engine is changed.",
      f"- Trades: {a.trades}; 5m snapshot: {a.snapshot}; candidates: {len(trades)}",
      f"- Fees: {a.fee_bps_per_side:g} bps per side; adverse entry and exit slippage scenarios: {slips} bps per side.",
      "- Net R/R applies fees to entry and exit notionals and adverse exit slippage to TP1/stop. It is an economic payoff ratio, not a simulated trade return.",
      "- Rejected candidates have no realized outcomes; passing an eligibility screen does not prove profitability.", "",
      "## All candidates", "",
      "| Slip bps/side | Route | N | Gross R/R >=1 | Net R/R >=1 | Mean gross R/R | Mean net R/R |",
      "|---:|---|---:|---:|---:|---:|---:|"]
    for x in summary:
        lines.append(f"| {x['slippage_bps_each_side']} | {x['route']} | {x['candidates']} | {x['gross_1r_pass']} | {x['net_1r_pass']} | {x['mean_gross_rr']:.4f} | {x['mean_net_rr']:.4f} |")
    lines += ["", "## Historically rejected candidates only", "",
      "| Slip bps/side | Route | N rejected | Gross R/R >=1 | Net R/R >=1 |",
      "|---:|---|---:|---:|---:|"]
    for (slip, route), xs in sorted(rej.items()):
        lines.append(f"| {slip} | {route} | {len(xs)} | {sum(x['passes_gross_1r'] for x in xs)} | {sum(x['passes_net_1r'] for x in xs)} |")
    checks = [x.get("matches_recorded_5bps_fill") for x in out if x["slippage_bps_each_side"] == 5]
    lines += ["", f"5 bps fill reconciliation: {sum(v is True for v in checks)}/{len(checks)} matched recorded entry_fill.",
      "", "## Interpretation", "",
      "- Gross fill R/R tests TP1 after entry slippage, before fees and exit slippage.",
      "- Net cost-adjusted R/R includes adverse exit slippage and round-trip fees on both outcomes.",
      "- Required TP1 price is the target where modeled net reward equals modeled net risk; see the detail CSV for its planned-R equivalent.",
      "- This model omits spread dynamics, market impact, queue position, partial-exit path dependence, and venue-specific execution effects.",
      "", "## Reproduction", "",
      f"python v4_execution_cost_diagnostic.py --trades {a.trades} --snapshot {a.snapshot} --output-prefix {a.output_prefix}", ""]
    prefix.with_suffix(".md").write_text("\n".join(lines), encoding="utf-8")
    print(json.dumps({"candidate_count": len(trades), "scenario_rows": len(out),
                      "fill_reconciliation": f"{sum(v is True for v in checks)}/{len(checks)}",
                      "summary": summary}, indent=2))

if __name__ == "__main__":
    main()
